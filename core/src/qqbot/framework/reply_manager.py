"""被动回复上下文管理：msg_seq 分配、超限与过期判定。

官方约束（20261117 更新后）：
- 单聊：60 分钟内同一 msg_id 最多回复 4 次，msg_seq 递增
- 群聊：60 分钟内同一 msg_id 最多回复 5 次（机器人为群主/管理员时 50 次，
  框架无法自行判定管理员身份，本地保持保守的 5 次 —— 见 _SCENE_PARAMS）
- 群消息的 msg_id 也可用于单聊接口私聊回复发送者，与群内回复**共用**次数上限
  （按群消息规则计）—— 本管理器按 msg_id 唯一存上下文，跨场景共用天然成立
"""

import asyncio
import time
from contextlib import suppress
from dataclasses import dataclass, field

from qqbot.logging import get_logger

log = get_logger("reply")

# 各场景的被动回复参数。
# group.ttl：官方 20261117 由 300 秒延长至 3600 秒（群内回复与私聊回复均适用）。
# group.max_replies：管理群可到 50，但框架判定不了机器人是否为该群管理员，
# 保守取 5 —— 宁可早拒绝也不把必然被平台拒的请求放出去。
_SCENE_PARAMS: dict[str, dict[str, int]] = {
    "c2c": {"max_replies": 4, "ttl": 3600},
    "group": {"max_replies": 5, "ttl": 3600},
}

# 过期上下文清理间隔（秒）
_CLEANUP_INTERVAL = 60


@dataclass
class ReplyContext:
    """一条消息的被动回复上下文。"""

    msg_id: str
    event_type: str
    msg_seq: int = 0  # 最近一次分配的 msg_seq
    created_at: float = field(default_factory=time.time)
    reply_count: int = 0
    max_replies: int = 4
    ttl: int = 3600

    @property
    def expired(self) -> bool:
        """是否已超过被动回复有效期。"""
        return time.time() - self.created_at > self.ttl


class ReplyManager:
    """被动回复上下文管理器。"""

    def __init__(self) -> None:
        self._contexts: dict[str, ReplyContext] = {}
        self._cleanup_task: asyncio.Task | None = None

    def create_context(self, msg_id: str, event_type: str, scene: str = "c2c") -> ReplyContext:
        """为收到的消息创建被动回复上下文（由 Dispatcher 在分发时调用）。

        同一 msg_id 只创建一次：已存在时返回现有上下文，避免重置回复计数。

        **参数 `msg_id` 也接受事件的 `event_id`** —— 官方「msg_id 与 event_id 二选一」，
        两者都是「一次被动回复的凭据」，在计数与过期语义上没有区别。事件型凭据由
        `Dispatcher.dispatch_event` 在事件带 `event_id` 时创建（覆盖
        `INTERACTION_CREATE` / `GROUP_ADD_ROBOT` / `GROUP_MSG_RECEIVE` /
        `C2C_MSG_RECEIVE` / `FRIEND_ADD`）。

        注意：event_id 的次数与时长上限**官方未写明**，这里沿用该场景 msg_id 的口径
        （群 5 次 / 3600 秒，单聊 4 次 / 3600 秒）—— 本地计数偏保守，宁可早拒绝，
        不会真的把平台允许的请求挡在本地。
        """
        existing = self._contexts.get(msg_id)
        if existing is not None:
            return existing
        params = _SCENE_PARAMS.get(scene, _SCENE_PARAMS["c2c"])
        ctx = ReplyContext(
            msg_id=msg_id,
            event_type=event_type,
            max_replies=params["max_replies"],
            ttl=params["ttl"],
        )
        self._contexts[msg_id] = ctx
        return ctx

    def get_next_seq(self, msg_id: str) -> int | None:
        """获取下一个 msg_seq；超限或过期返回 None（调用方应放弃回复）。

        参数同上：`msg_id` 也可能是事件的 `event_id`。
        """
        ctx = self._contexts.get(msg_id)
        if ctx is None:
            log.warning("被动回复缺少上下文：msg_id={}", msg_id)
            return None
        if ctx.expired:
            log.warning(
                "被动回复已过期：msg_id={}（有效期 {} 秒，创建于 {:.0f} 秒前）",
                msg_id, ctx.ttl, time.time() - ctx.created_at,
            )
            return None
        if ctx.reply_count >= ctx.max_replies:
            log.warning(
                "被动回复超限：msg_id={} 已回复 {}/{} 次",
                msg_id, ctx.reply_count, ctx.max_replies,
            )
            return None
        ctx.reply_count += 1
        ctx.msg_seq = ctx.reply_count
        return ctx.msg_seq

    def start(self) -> None:
        """启动过期上下文清理后台任务。"""
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup_loop(), name="reply-cleanup")

    async def stop(self) -> None:
        """停止清理任务。"""
        if self._cleanup_task is not None:
            self._cleanup_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._cleanup_task
            self._cleanup_task = None

    async def _cleanup_loop(self) -> None:
        while True:
            await asyncio.sleep(_CLEANUP_INTERVAL)
            self._cleanup()

    def _cleanup(self) -> None:
        """清理过期上下文。"""
        expired = [msg_id for msg_id, ctx in self._contexts.items() if ctx.expired]
        for msg_id in expired:
            self._contexts.pop(msg_id, None)
        if expired:
            log.debug("已清理 {} 条过期回复上下文", len(expired))
