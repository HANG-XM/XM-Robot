"""消息发送器：被动回复统一入口。

- 自动携带被动凭据（msg_id 优先，事件型用 event_id）与 msg_seq（插件禁止手写）
- 不做本地频控：失败（含平台 40034128/429）交由调用方/插件处理

图文卡片（msg_type=8）走 Route 旁路：botpy 1.0.2 的 `post_group_message` /
`post_c2c_message` 没有 `card` 形参（官方 20261028 才加的能力），只能自己拼
`/v2/{groups|users}/{id}/messages` 请求体 —— 与素材管理同一手法，鉴权/token/
域名仍由 botpy 的 `_http` 负责，不重写 HTTP 层。
"""

import time
from typing import Any

from botpy.errors import ApiError
from botpy.http import Route

from qqbot.framework.card import build_card
from qqbot.framework.errors import QQBotFrameworkError, ReplyExhaustedError, err_code
from qqbot.framework.normalizer import MessageEvent
from qqbot.framework.reply_manager import ReplyManager
from qqbot.logging import get_logger

log = get_logger("sender")


def reply_credential(event: Any) -> str:
    """取被动回复凭据：消息事件用 msg_id，事件型用 event_id（官方「二选一」）。

    **msg_id 优先** —— 保证既有消息事件的被动回复路径完全不变（零回归）。
    事件型凭据只对官方列出的这几类事件有效：
    `INTERACTION_CREATE` / `GROUP_ADD_ROBOT` / `GROUP_MSG_RECEIVE`（群）、
    `INTERACTION_CREATE` / `C2C_MSG_RECEIVE` / `FRIEND_ADD`（单聊）。
    """
    return getattr(event, "msg_id", "") or getattr(event, "event_id", "") or ""


def event_scene(event: Any) -> str:
    """判断发送通道：消息事件读 `message_scene`，事件型按 `group_openid` 是否存在推断。"""
    scene = getattr(event, "message_scene", None)
    if scene:
        return scene
    return "group" if getattr(event, "group_openid", None) else "c2c"


class PrivateReplyEvent:
    """群消息事件 → 「私聊回复发送者」的目标投影（官方 20261117 新增能力）。

    群消息的 msg_id 可用于单聊发送接口（`POST /v2/users/{user_openid}/messages`），
    私聊回复该消息的发送者（要求其与机器人为好友关系）；有效期与次数按**群消息**
    规则计算，且与群内回复**共用**次数上限。

    投影只改三件事，其余属性全部落到原事件：

    - `message_scene="c2c"` → `_post` 走单聊通道、`_record_sent` 按单聊场景广播
    - `user_openid` 不变（群事件里它本来就是发送者的 member_openid）
    - 被动凭据 `msg_id` / `event_id` 透传 —— `ReplyManager` 按 msg_id 唯一存
      上下文，私聊回复取 seq 消耗的就是群消息自己的计数，「共用上限」天然成立
    - `group_openid` 透传：入库行仍能看出这条单聊是从哪个群的消息回复出来的
    """

    __slots__ = ("_event",)

    def __init__(self, event: Any) -> None:
        self._event = event

    @property
    def message_scene(self) -> str:
        return "c2c"

    @property
    def user_openid(self) -> str | None:
        return self._event.user_openid

    @property
    def group_openid(self) -> str | None:
        return self._event.group_openid

    @property
    def msg_id(self) -> str:
        return getattr(self._event, "msg_id", "") or ""

    @property
    def event_id(self) -> str:
        return getattr(self._event, "event_id", "") or ""

    def __getattr__(self, name: str) -> Any:
        # author / raw / mentions 等其余属性直接透传原事件
        return getattr(self._event, name)


class MessageSender:
    """被动回复发送器。"""

    def __init__(self, api: Any, reply_manager: ReplyManager, bus: Any = None) -> None:
        self.api = api
        self.reply_manager = reply_manager
        # EventBus：发送成功后写库 + 广播 message.sent（app 组装时注入，可为 None）
        self.bus = bus

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    async def reply(
        self,
        event: MessageEvent,
        content: str,
        msg_type: int = 0,
        keyboard: dict | None = None,
    ) -> Any:
        """文本被动回复（msg_type=0）。超限/过期抛 ReplyExhaustedError。

        keyboard：内嵌键盘（按钮）载荷，见 `qqbot.plugin.build_keyboard()`。
        """
        msg_seq = self._next_seq(event)
        return await self._post(
            event, msg_seq, msg_type=msg_type, content=content, keyboard=keyboard
        )

    def _markdown_payload(self, md: str, force_verify: bool) -> dict[str, Any]:
        """构造 markdown 请求体（reply_markdown 与 reply_private_markdown 共用）。"""
        markdown: dict[str, Any] = {"content": md}
        if force_verify:
            # 只在开启时传：官方默认 false，显式传 False 与不传等价，少一个字段少一处漂移
            markdown["force_verify_image_resource"] = True
        return markdown

    async def reply_markdown(
        self,
        event: MessageEvent,
        md: str,
        keyboard: dict | None = None,
        force_verify: bool = False,
    ) -> Any:
        """Markdown 被动回复（msg_type=2，content 必须为空）。可附带内嵌键盘。

        force_verify=True 时打开官方 `force_verify_image_resource`：正文里的图片
        **转存失败会直接报错、消息不再发出**；默认（False）平台会吞掉失败，照常发出
        一条图裂的消息，且不给任何错误（官方 20260810 新增的可选参数）。

        什么时候该开：正文引用的是 `qqbot-media://` 素材（90 天滑动过期）或外部图床，
        图片挂掉就必须知道。代价是**这条消息彻底发不出去** —— 宁可报错也不要
        用户收到一条图裂公告时才值得开。
        """
        msg_seq = self._next_seq(event)
        return await self._post(
            event, msg_seq, msg_type=2, markdown=self._markdown_payload(md, force_verify),
            keyboard=keyboard,
        )

    async def reply_media(self, event: MessageEvent, file_info: str) -> Any:
        """富媒体被动回复（msg_type=7，media.file_info 来自上传接口）。"""
        msg_seq = self._next_seq(event)
        return await self._post(event, msg_seq, msg_type=7, media={"file_info": file_info})

    async def reply_card(
        self,
        event: MessageEvent,
        title: str,
        description: str,
        url: str,
        pic_url: str,
        keyboard: dict | None = None,
    ) -> Any:
        """图文卡片被动回复（msg_type=8）。四字段全部必填，校验见 `build_card()`。

        官方 20261028 新增，群聊与单聊都支持。**注意**：`url` / `pic_url` 必须是
        公网可访问的 https 链接，本地图片请先上传（素材管理的 `qqbot-media://` 能否
        用于 `pic_url` 官方未写明，本地先按「必须 https」拦）。

        keyboard: 内嵌键盘载荷，用 `build_keyboard()` 构造。发送接口的 schema 里
        `card` 与 `keyboard` 是**同一层的并列字段**，因此可以一起发 —— 但官方文档
        没有写「图文卡片会不会渲染按钮」，**真机未验证**；发出去没按钮时，改用
        `reply_markdown(md, keyboard=...)`（那条路径的按钮已验证可用）。
        """
        card = build_card(title, description, url, pic_url)
        msg_seq = self._next_seq(event)
        return await self._post(
            event, msg_seq, msg_type=8, card=card, keyboard=keyboard
        )

    # ---------- 私聊回复群消息发送者（官方 20261117 新增） ----------

    def _require_group_for_private(self, event: Any) -> None:
        """私聊回复只对群消息有意义：凭据是群消息的 msg_id，单聊事件没有可用的群凭据。"""
        if event_scene(event) != "group":
            raise RuntimeError(
                "reply_private 只支持群消息事件（凭据必须是群消息的 msg_id）；"
                "单聊场景请直接用 ctx.reply()"
            )

    async def reply_private(
        self,
        event: MessageEvent,
        content: str,
        msg_type: int = 0,
        keyboard: dict | None = None,
    ) -> Any:
        """私聊回复群消息的发送者（msg_type=0）。

        用群消息的 msg_id 作为单聊发送接口的被动凭据 —— 官方 20261117：
        有效期与次数按群消息规则计算，且**与群内回复共用次数上限**。
        发送者必须与机器人为好友关系，否则平台拒绝（错误原样抛出，不吞）。
        """
        self._require_group_for_private(event)
        msg_seq = self._next_seq(event)
        return await self._post(
            PrivateReplyEvent(event), msg_seq, msg_type=msg_type, content=content,
            keyboard=keyboard,
        )

    async def reply_private_markdown(
        self,
        event: MessageEvent,
        md: str,
        keyboard: dict | None = None,
        force_verify: bool = False,
    ) -> Any:
        """私聊回复群消息的发送者（msg_type=2，Markdown）。凭据与共用规则同 reply_private。"""
        self._require_group_for_private(event)
        msg_seq = self._next_seq(event)
        return await self._post(
            PrivateReplyEvent(event), msg_seq, msg_type=2,
            markdown=self._markdown_payload(md, force_verify), keyboard=keyboard,
        )

    async def reply_private_media(self, event: MessageEvent, file_info: str) -> Any:
        """私聊回复群消息的发送者（msg_type=7 富媒体）。

        file_info 必须来自**单聊上传接口**（上传端点跨场景不互通，见 rich_media）；
        `ctx.reply_private_media` 会自动按单聊场景上传，插件不要手拼这个值。
        """
        self._require_group_for_private(event)
        msg_seq = self._next_seq(event)
        return await self._post(
            PrivateReplyEvent(event), msg_seq, msg_type=7, media={"file_info": file_info}
        )

    async def reply_private_card(
        self,
        event: MessageEvent,
        title: str,
        description: str,
        url: str,
        pic_url: str,
        keyboard: dict | None = None,
    ) -> Any:
        """私聊回复群消息的发送者（msg_type=8 图文卡片）。凭据与共用规则同 reply_private。"""
        self._require_group_for_private(event)
        card = build_card(title, description, url, pic_url)
        msg_seq = self._next_seq(event)
        return await self._post(
            PrivateReplyEvent(event), msg_seq, msg_type=8, card=card, keyboard=keyboard
        )

    def _next_seq(self, event: Any) -> int:
        """取下一个 msg_seq；None 表示超限或过期，直接抛 ReplyExhaustedError，不再重试。"""
        key = reply_credential(event)
        msg_seq = self.reply_manager.get_next_seq(key)
        if msg_seq is None:
            raise ReplyExhaustedError(
                f"被动回复超限或过期，放弃发送：credential={key} scene={event_scene(event)}"
            )
        return msg_seq

    async def _post(
        self,
        event: Any,
        msg_seq: int,
        *,
        msg_type: int,
        content: str | None = None,
        markdown: dict | None = None,
        media: dict | None = None,
        keyboard: dict | None = None,
        card: dict | None = None,
    ) -> Any:
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法发送消息")

        # 被动凭据：官方「msg_id 与 event_id 二选一」。msg_seq 只在 msg_id 路径上传
        # （官方：「msg_seq ... 与 msg_id 联合使用」），event_id 路径不传，避免未定义行为。
        msg_id = getattr(event, "msg_id", "") or None
        event_id = None if msg_id else (getattr(event, "event_id", "") or None)

        if card is not None:
            # msg_type=8：botpy 无 card 形参，走 Route 旁路（见模块 docstring）
            result = await self._post_card(event, card, msg_id, event_id, msg_seq, keyboard)
        else:
            try:
                if event_scene(event) == "c2c":
                    result = await self.api.post_c2c_message(
                        openid=event.user_openid,
                        msg_type=msg_type,
                        content=content,
                        markdown=markdown,
                        media=media,
                        keyboard=keyboard,
                        msg_id=msg_id,
                        event_id=event_id,
                        msg_seq=msg_seq if msg_id else None,
                    )
                else:
                    result = await self.api.post_group_message(
                        group_openid=event.group_openid,
                        msg_type=msg_type,
                        content=content,
                        markdown=markdown,
                        media=media,
                        keyboard=keyboard,
                        msg_id=msg_id,
                        event_id=event_id,
                        msg_seq=msg_seq if msg_id else None,
                    )
            except ApiError as e:
                if e.code == 40034128:
                    # 平台判定被动回复超限：转为框架异常，交由插件处理
                    raise ReplyExhaustedError(
                        f"平台判定被动回复超限(40034128)：credential={reply_credential(event)}"
                        f" msg_seq={msg_seq}"
                    ) from e
                if e.code == 40034102:
                    # 主动消息无权限：不吞掉，明确记录日志后原样抛出
                    log.error(
                        "平台拒绝发送(40034102 主动消息无权限)：scene={} msg_id={} msg_seq={}",
                        event_scene(event), msg_id, msg_seq,
                    )
                raise
        await self._record_sent(event, msg_id, msg_type, content, markdown, card)
        return result

    async def _post_card(
        self,
        event: Any,
        card: dict,
        msg_id: str | None,
        event_id: str | None,
        msg_seq: int,
        keyboard: dict | None = None,
    ) -> Any:
        """msg_type=8 的发送出口：手拼 body 走 Route 旁路。

        botpy 的 `_http.request` 在超时/连接重置时会**静默返回 None**（源码里
        `except asyncio.TimeoutError: return`），所以这里把 None 显式判成失败 ——
        否则调用方会以为发出去了、库里还会多一条没送达的记录。

        keyboard 必须**在这里**塞进 body：msg_type=8 的请求完全绕开了 SDK 的
        `post_group_message`，`_post()` 拿到的 keyboard 不会自动出现在请求体里，
        漏这一行就是「调用方传了按钮、平台收到的是没有按钮的卡片」，且无任何报错。
        """
        body: dict[str, Any] = {"msg_type": 8, "card": card}
        if keyboard:
            body["keyboard"] = keyboard
        if msg_id:
            body["msg_id"] = msg_id
            body["msg_seq"] = msg_seq
        elif event_id:
            body["event_id"] = event_id

        if event_scene(event) == "c2c":
            route = Route(
                "POST", "/v2/users/{user_openid}/messages", user_openid=event.user_openid
            )
        else:
            route = Route(
                "POST", "/v2/groups/{group_openid}/messages", group_openid=event.group_openid
            )

        try:
            result = await self.api._http.request(route, json=body)
        except ApiError as e:
            if e.code == 40034128:
                raise ReplyExhaustedError(
                    f"平台判定被动回复超限(40034128)：credential={reply_credential(event)}"
                    f" msg_seq={msg_seq}"
                ) from e
            raise QQBotFrameworkError(
                f"图文卡片发送失败(平台 {err_code(e)})：msg_seq={msg_seq}"
            ) from e
        except RuntimeError as e:
            # HTTP 层错误（ForbiddenError / NotFoundError 等，无业务码）
            raise QQBotFrameworkError(
                f"图文卡片发送失败({err_code(e)})：msg_seq={msg_seq}"
            ) from e

        if result is None:
            raise QQBotFrameworkError(
                f"图文卡片发送未收到响应（超时或连接中断，是否送达未知）：msg_seq={msg_seq}"
            )
        return result

    async def _record_sent(self, event: Any, msg_id: str | None, msg_type: int,
                     content: str | None, markdown: dict | None,
                     card: dict | None = None) -> None:
        """发送成功后记录「发出」行：写 messages 表（direction=out）+ 广播 message.sent。

        只在 _post 成功出口调用 —— 失败的消息不入库（库里只留真实发出去的）。
        两个副作用都各自兜底：写库失败/总线异常只记日志，绝不影响发送结果本身。

        card 也必须落文本：msg_type=8 的 content/markdown 都是空的，只记这两个字段
        会让消息流里出现一个**空气泡**（前端只有 msg_type==7 的「[媒体消息]」兜底）。

        写库与广播的字段集合**刻意不同**（见 row / payload 两处注释）：
        `message_scene` 只进广播、不进库 —— messages 表没有这一列，前端回填时
        由 /api/messages/recent 现推；若混在一起交给 ORM，会靠 SQLModel 的
        「未知字段静默忽略」兜住，哪天策略一变就成了写库失败。
        """
        sent_content = content or ""
        if card and card.get("content", {}).get("title"):
            sent_content = f"[图文卡片] {card['content']['title']}"
        elif markdown and markdown.get("content"):
            sent_content = markdown["content"]
        # row：messages 表的真实列（与 models.Message 字段一一对应，多一个都不给）
        row = {
            "msg_id": msg_id or "",
            "event_type": "",
            "user_openid": getattr(event, "user_openid", None),
            "group_openid": getattr(event, "group_openid", None),
            "content": sent_content,
            "message_type": msg_type,
            # 出站**不记附件**：reply_media 手里只有上传接口返回的 file_info（平台内部
            # 引用），既不是可展示的 URL 也没有文件名，存下来前端也只能显示占位。
            # 但这一列必须显式出现 —— 这里的字段集合与表列被测试钉成完全相等，
            # 少写一个键就会红（那是防止 ORM 静默吞字段的唯一护栏）。
            "media": None,
            # 入站才有作者信息；出站是机器人自己发的，昵称头像无意义，
            # 但这一列必须显式出现 —— 字段集合与表列被测试钉成完全相等。
            "author": None,
            "direction": "out",
            # 出站消息不存在「被黑名单拦下」这回事（拦的是入站），但列必须显式出现：
            # 这里的字段集合与表列被测试钉成完全相等，少写一个键就会红。
            "blocked": 0,
            "timestamp": int(time.time()),
        }
        # payload：WS 契约（electron 消息流按 message_scene 做场景过滤，实时路径只认它）
        payload = {**row, "message_scene": event_scene(event)}
        try:
            from qqbot.storage import models as storage_models
            from qqbot.storage.db import get_session

            with get_session() as session:
                session.add(storage_models.Message(**row))
                session.commit()
        except Exception:
            log.warning("发送消息写库失败（不影响发送）", exc_info=True)
        if self.bus is not None:
            try:
                await self.bus.publish("message.sent", payload)
            except Exception:
                log.warning("message.sent 总线广播失败（不影响发送）", exc_info=True)
