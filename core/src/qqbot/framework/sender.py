"""消息发送器：被动回复统一入口。

- 自动携带被动凭据（msg_id 优先，事件型用 event_id）与 msg_seq（插件禁止手写）
- 不做本地频控：失败（含平台 40034128/429）交由调用方/插件处理
"""

from typing import Any

from botpy.errors import ApiError

from qqbot.framework.errors import ReplyExhaustedError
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


class MessageSender:
    """被动回复发送器。"""

    def __init__(self, api: Any, reply_manager: ReplyManager) -> None:
        self.api = api
        self.reply_manager = reply_manager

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

    async def reply_markdown(
        self, event: MessageEvent, md: str, keyboard: dict | None = None
    ) -> Any:
        """Markdown 被动回复（msg_type=2，content 必须为空）。可附带内嵌键盘。"""
        msg_seq = self._next_seq(event)
        return await self._post(
            event, msg_seq, msg_type=2, markdown={"content": md}, keyboard=keyboard
        )

    async def reply_media(self, event: MessageEvent, file_info: str) -> Any:
        """富媒体被动回复（msg_type=7，media.file_info 来自上传接口）。"""
        msg_seq = self._next_seq(event)
        return await self._post(event, msg_seq, msg_type=7, media={"file_info": file_info})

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
    ) -> Any:
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法发送消息")

        # 被动凭据：官方「msg_id 与 event_id 二选一」。msg_seq 只在 msg_id 路径上传
        # （官方：「msg_seq ... 与 msg_id 联合使用」），event_id 路径不传，避免未定义行为。
        msg_id = getattr(event, "msg_id", "") or None
        event_id = None if msg_id else (getattr(event, "event_id", "") or None)

        try:
            if event_scene(event) == "c2c":
                return await self.api.post_c2c_message(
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
            return await self.api.post_group_message(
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
