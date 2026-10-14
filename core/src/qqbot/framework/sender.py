"""消息发送器：被动回复统一入口。

- 自动携带 msg_id + msg_seq（插件禁止手写）
- 不做本地频控：失败（含平台 40034128/429）交由调用方/插件处理
"""

from typing import Any

from botpy.errors import ApiError

from qqbot.framework.errors import ReplyExhaustedError
from qqbot.framework.normalizer import MessageEvent
from qqbot.framework.reply_manager import ReplyManager
from qqbot.logging import get_logger

log = get_logger("sender")


class MessageSender:
    """被动回复发送器。"""

    def __init__(self, api: Any, reply_manager: ReplyManager) -> None:
        self.api = api
        self.reply_manager = reply_manager

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    async def reply(self, event: MessageEvent, content: str, msg_type: int = 0) -> Any:
        """文本被动回复（msg_type=0）。超限/过期抛 ReplyExhaustedError。"""
        msg_seq = self._next_seq(event)
        return await self._post(event, msg_seq, msg_type=msg_type, content=content)

    async def reply_markdown(self, event: MessageEvent, md: str) -> Any:
        """Markdown 被动回复（msg_type=2，content 必须为空）。"""
        msg_seq = self._next_seq(event)
        return await self._post(event, msg_seq, msg_type=2, markdown={"content": md})

    async def reply_media(self, event: MessageEvent, file_info: str) -> Any:
        """富媒体被动回复（msg_type=7，media.file_info 来自上传接口）。"""
        msg_seq = self._next_seq(event)
        return await self._post(event, msg_seq, msg_type=7, media={"file_info": file_info})

    def _next_seq(self, event: MessageEvent) -> int:
        """取下一个 msg_seq；None 表示超限或过期，直接抛 ReplyExhaustedError，不再重试。"""
        msg_seq = self.reply_manager.get_next_seq(event.msg_id)
        if msg_seq is None:
            raise ReplyExhaustedError(
                f"被动回复超限或过期，放弃发送：msg_id={event.msg_id} scene={event.message_scene}"
            )
        return msg_seq

    async def _post(
        self,
        event: MessageEvent,
        msg_seq: int,
        *,
        msg_type: int,
        content: str | None = None,
        markdown: dict | None = None,
        media: dict | None = None,
    ) -> Any:
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法发送消息")

        try:
            if event.message_scene == "c2c":
                return await self.api.post_c2c_message(
                    openid=event.user_openid,
                    msg_type=msg_type,
                    content=content,
                    markdown=markdown,
                    media=media,
                    msg_id=event.msg_id,
                    msg_seq=msg_seq,
                )
            return await self.api.post_group_message(
                group_openid=event.group_openid,
                msg_type=msg_type,
                content=content,
                markdown=markdown,
                media=media,
                msg_id=event.msg_id,
                msg_seq=msg_seq,
            )
        except ApiError as e:
            if e.code == 40034128:
                # 平台判定被动回复超限：转为框架异常，交由插件处理
                raise ReplyExhaustedError(
                    f"平台判定被动回复超限(40034128)：msg_id={event.msg_id} msg_seq={msg_seq}"
                ) from e
            if e.code == 40034102:
                # 主动消息无权限：不吞掉，明确记录日志后原样抛出
                log.error(
                    "平台拒绝发送(40034102 主动消息无权限)：scene={} msg_id={} msg_seq={}",
                    event.message_scene, event.msg_id, msg_seq,
                )
            raise
