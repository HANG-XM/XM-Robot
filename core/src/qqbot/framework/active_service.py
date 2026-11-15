"""主动消息服务：排队 + 间隔控制 + 每日额度 + 429 退避重试。

设计原则：主动消息失败成本高（额度有限、平台频控严格），必须本地排队。

频控依据（官方 API v2）：
- 单聊：10 QPS（认证机器人）→ 并发上限 Semaphore(10)
- 群聊：60 QPM（约 1/秒）→ 并发上限 Semaphore(1)
- 单关系：20 QPM → 同一 target_id 发送间隔 >= 3 秒
- 每日额度：每 target 1000 条 → SQLite 当日计数预检，超限直接拒绝
"""

import asyncio
import contextlib
import time
import weakref
from datetime import date
from typing import Any

from botpy.errors import ApiError
from sqlmodel import select

from qqbot.framework import audit
from qqbot.framework.errors import (
    ActivePermissionError,
    ActiveQuotaExceededError,
    WakeupIntervalError,
)
from qqbot.framework.notify import publish_notify
from qqbot.framework.normalizer import dump_media
from qqbot.logging import get_logger
from qqbot.storage import models

log = get_logger("active_service")

# 主动消息错误码
_ERR_ACTIVE_FORBIDDEN = 40034102  # 主动消息无权限（未关注/未入库等）
_ERR_RATE_LIMITED = 429           # 平台频控
_ERR_WAKEUP_INTERVAL = 40034122   # 互动召回间隔不足


class ActiveMessageService:
    """主动消息服务。

    storage 参数为 qqbot.storage.db 模块（提供 get_session）。
    """

    DAILY_LIMIT = 1000

    def __init__(self, api: Any, storage: Any) -> None:
        self.api = api
        self._storage = storage
        self.bus: Any = None  # 可选：事件总线，用于 notify 通知
        self._c2c_sem = asyncio.Semaphore(10)   # 单聊并发上限（10 QPS）
        self._group_sem = asyncio.Semaphore(1)  # 群聊并发上限（60 QPM，约 1/秒）
        self._last_sent: dict[str, float] = {}  # target_id -> 上次发送时间（monotonic）
        # target_id -> 单关系互斥锁（弱引用：无协程引用时自动回收，避免无界增长）
        self._relation_locks: weakref.WeakValueDictionary[str, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )
        self._relation_interval = 3.0           # 单关系 20 QPM，间隔 >= 3 秒
        self._max_retries = 3                   # 429 指数退避最大重试次数

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    def set_bus(self, bus: Any) -> None:
        """注入事件总线，用于关键事件通知（额度耗尽/权限拒绝）。"""
        self.bus = bus

    async def _notify(self, kind: str, title: str, detail: str) -> None:
        """发布关键事件通知（经 framework.bus，供 Electron 分级提示）。"""
        await publish_notify(self.bus, kind, title, detail)

    # ---------- 对外接口 ----------

    async def send_c2c(
        self, user_openid: str, content: str, msg_type: int = 0,
        media: dict | None = None, media_meta: dict | None = None,
    ) -> Any:
        """单聊主动消息。`media` 为 `{"file_info": ...}`（msg_type=7 时用）。

        `media_meta` 只用于消息流回显（content_type / filename），与 `media`
        分开传：前者是给人看的，后者是给平台看的，混在一起会让人误以为
        file_info 能展示。
        """
        return await self._send(
            "c2c", user_openid, content, msg_type, self._c2c_sem,
            media=media, media_meta=media_meta,
        )

    async def send_group(
        self, group_openid: str, content: str, msg_type: int = 0,
        media: dict | None = None, media_meta: dict | None = None,
    ) -> Any:
        """群聊主动消息。`media` 为 `{"file_info": ...}`（msg_type=7 时用）。"""
        return await self._send(
            "group", group_openid, content, msg_type, self._group_sem,
            media=media, media_meta=media_meta,
        )

    async def wakeup(self, user_openid: str, content: str) -> Any:
        """互动召回消息（is_wakeup=True，与 msg_id/event_id 互斥）。"""
        self._require_api()
        try:
            result = await self.api.post_c2c_message(
                openid=user_openid,
                msg_type=0,
                content=content,
                is_wakeup=True,
            )
        except ApiError as e:
            if e.code == _ERR_WAKEUP_INTERVAL:
                raise WakeupIntervalError(
                    f"互动召回间隔不足(40034122)：user={user_openid}"
                ) from e
            if e.code == _ERR_ACTIVE_FORBIDDEN:
                log.error("平台拒绝互动召回(40034102 主动消息无权限)：user={}", user_openid)
                raise ActivePermissionError(
                    f"互动召回无权限(40034102)：user={user_openid}"
                ) from e
            raise
        # 召回也是一条真实发出去的单聊消息，同样要能在消息流里看到
        await self._record_sent("c2c", user_openid, content, 0, result, audit_action="active.wakeup")
        return result

    def get_quota(self) -> dict:
        """当日主动消息用量：{date, limit, items: [{target_id, scene, count}]}。"""
        today = date.today().isoformat()
        with self._storage.get_session() as session:
            rows = session.exec(
                select(models.ActiveMsgCounter).where(models.ActiveMsgCounter.date == today)
            ).all()
        return {
            "date": today,
            "limit": self.DAILY_LIMIT,
            "items": [
                {"target_id": r.target_id, "scene": r.scene, "count": r.count}
                for r in rows
            ],
        }

    # ---------- 内部流程 ----------

    async def _send(
        self,
        scene: str,
        target_id: str,
        content: str,
        msg_type: int,
        sem: asyncio.Semaphore,
        media: dict | None = None,
        media_meta: dict | None = None,
    ) -> Any:
        # 信号量在外层（QPS 并发上限），单关系锁在内层（间隔/配额串行化）
        async with sem:
            lock = self._relation_lock(target_id)
            async with lock:
                # a. 每日额度预检：锁内执行，并发下不会同时穿透
                self._check_quota(target_id, scene)
                # b. 单关系间隔控制：读间隔-等待-发送-写间隔在同一锁内
                await self._wait_interval(target_id)
                result = await self._send_with_retry(
                    scene, target_id, content, msg_type, media=media
                )
                self._last_sent[target_id] = time.monotonic()
                self._increment(target_id, scene)
                # c. 记账：写 messages(direction=out) + 广播 message.sent
                #    顺序上放在额度计数之后 —— 额度是「平台用掉了多少次」，记账是
                #    「界面上看得到什么」，两者互不依赖，任一失败都不能回滚另一个。
                await self._record_sent(
                    scene, target_id, content, msg_type, result,
                    audit_action="active.send_group" if scene == "group" else "active.send_c2c",
                    media_meta=media_meta,
                )
                return result

    async def _record_sent(
        self,
        scene: str,
        target_id: str,
        content: str,
        msg_type: int,
        result: Any,
        audit_action: str | None = None,
        media_meta: dict | None = None,
    ) -> None:
        """主动消息发出后的记账：messages 表 direction=out + 广播 message.sent。

        口径与 `MessageSender._record_sent` 一致：只在成功出口调用，两个副作用
        各自兜底（写库/广播失败只记 warning，绝不影响发送结果本身）。

        **result 为 None 时不记账**：botpy 的 `_http.request` 超时/连接重置会静默
        返回 None，此时是否送达未知。写一条 out 行会让消息流显示一条「可能没到」
        的消息，与 sender 图文卡片出口的判定保持一致。

        `message_scene` 只进广播不进库 —— messages 表没有这一列，前端回填时由
        /api/messages/recent 按 group_openid 现推。
        """
        if result is None:
            log.warning(
                "主动消息未收到响应（超时或连接中断，是否送达未知），不写消息流："
                "scene={} target={}", scene, target_id,
            )
            return
        is_group = scene == "group"
        # row：messages 表的真实列（与 models.Message 字段一一对应）
        row = {
            # 主动消息没有触发消息的 msg_id 可复用（被动回复才复用），留空
            "msg_id": "",
            "event_type": "",
            "user_openid": None if is_group else target_id,
            "group_openid": target_id if is_group else None,
            "content": content,
            "message_type": msg_type,
            # 出站附件只记「能给人看的部分」：content_type + filename。
            # 平台返回的 file_info 是内部引用（不是 URL），存下来前端也打不开，
            # 所以 media_meta 里不带 url —— 前端据此渲染「已发送·无预览」占位。
            # 这一列必须显式出现：写库字段集合与表列被测试钉成完全相等。
            "media": dump_media([media_meta]) if media_meta else None,
            "direction": "out",
            "timestamp": int(time.time()),
        }
        # payload：WS 契约（electron 消息流按 message_scene 做场景过滤）
        # media 这里必须**换成数组**：row 里是写库用的 JSON 文本，而实时气泡按
        # `Array.isArray(msg.media)` 判断，直接透传字符串会让附件在实时流里消失
        # （刷新后又出现，因为 /api/messages 走 load_media 解析）。入站的
        # `MessageEvent.to_payload()` 同样给数组，两边保持一致。
        payload = {
            **row,
            "message_scene": scene,
            "media": [media_meta] if media_meta else None,
        }
        try:
            with self._storage.get_session() as session:
                session.add(models.Message(**row))
                session.commit()
        except Exception:
            log.warning("主动消息写库失败（不影响发送）", exc_info=True)
        if self.bus is not None:
            try:
                await self.bus.publish("message.sent", payload)
            except Exception:
                log.warning("message.sent 总线广播失败（不影响发送）", exc_info=True)
        # 审计在记账最后一步：只走成功出口（result 非 None 已在上面 early-return）
        if audit_action:
            await audit.record(audit_action, scene=scene, target_id=target_id)

    def _relation_lock(self, target_id: str) -> asyncio.Lock:
        """取 target 级互斥锁（同一 target 的间隔与配额串行化）。

        协程持锁/等锁期间持有强引用，锁条目不会被回收；全部用完后弱引用
        条目自动消失，下一个协程新建锁，不存在双锁并发窗口。
        """
        lock = self._relation_locks.get(target_id)
        if lock is None:
            lock = asyncio.Lock()
            self._relation_locks[target_id] = lock
        return lock

    async def _send_with_retry(
        self, scene: str, target_id: str, content: str, msg_type: int,
        media: dict | None = None,
    ) -> Any:
        """发送 + 429 指数退避重试（最多 3 次）。"""
        self._require_api()
        for attempt in range(self._max_retries):
            try:
                if scene == "c2c":
                    return await self.api.post_c2c_message(
                        openid=target_id, msg_type=msg_type, content=content,
                        media=media,
                    )
                return await self.api.post_group_message(
                    group_openid=target_id, msg_type=msg_type, content=content,
                    media=media,
                )
            except ApiError as e:
                if e.code == _ERR_ACTIVE_FORBIDDEN:
                    # 40034102 主动消息无权限：不吞掉，明确记录后转换抛出
                    log.error(
                        "平台拒绝主动消息(40034102 无权限)：scene={} target={}",
                        scene, target_id,
                    )
                    await self._notify(
                        "active_forbidden", "主动消息发送失败",
                        f"scene={scene} target={target_id}：平台拒绝(40034102 无权限)",
                    )
                    raise ActivePermissionError(
                        f"主动消息无权限(40034102)：scene={scene} target={target_id}"
                    ) from e
                if e.code == _ERR_RATE_LIMITED and attempt < self._max_retries - 1:
                    wait = 2 ** attempt
                    log.warning(
                        "主动消息触发 429 频控：scene={} target={}，{}s 后第 {} 次重试",
                        scene, target_id, wait, attempt + 2,
                    )
                    await asyncio.sleep(wait)
                    continue
                raise

    async def _wait_interval(self, target_id: str) -> None:
        """单关系维度间隔控制：距上次发送不足 3 秒则等待。"""
        last = self._last_sent.get(target_id)
        if last is None:
            return
        delta = time.monotonic() - last
        if delta < self._relation_interval:
            wait = self._relation_interval - delta
            log.debug("单关系间隔控制：target={} 等待 {:.2f}s", target_id, wait)
            await asyncio.sleep(wait)

    def _check_quota(self, target_id: str, scene: str) -> None:
        """每日额度预检：当日计数 >= 1000 直接拒绝。"""
        count = self._today_count(target_id, scene)
        if count >= self.DAILY_LIMIT:
            # 额度耗尽：发布系统通知
            if self.bus is not None:
                import asyncio
                with contextlib.suppress(RuntimeError):
                    asyncio.get_running_loop().create_task(self._notify(
                        "quota_exhausted", "主动消息额度耗尽",
                        f"target={target_id} scene={scene} 已达 {count}/{self.DAILY_LIMIT}",
                    ))
            raise ActiveQuotaExceededError(
                f"主动消息每日额度已用尽：target={target_id} scene={scene} "
                f"count={count}/{self.DAILY_LIMIT}"
            )

    def _today_count(self, target_id: str, scene: str) -> int:
        today = date.today().isoformat()
        with self._storage.get_session() as session:
            row = session.get(models.ActiveMsgCounter, (target_id, scene, today))
            return row.count if row else 0

    def _increment(self, target_id: str, scene: str) -> None:
        today = date.today().isoformat()
        with self._storage.get_session() as session:
            row = session.get(models.ActiveMsgCounter, (target_id, scene, today))
            if row is None:
                row = models.ActiveMsgCounter(
                    target_id=target_id, scene=scene, date=today, count=0
                )
            row.count += 1
            row.updated_at = int(time.time())
            session.add(row)
            session.commit()

    def _require_api(self) -> None:
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法发送主动消息")
