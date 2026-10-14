"""富媒体服务：上传文件获取 file_info，再以 msg_type=7 被动回复发送。

流程：上传（post_*_file）-> file_info -> 发送（msg_type=7，经 sender 携带
msg_id + msg_seq）。单聊/群聊上传接口不互通，按事件场景选择端点。

注意：botpy 的整文件上传接口（post_*_file）以 URL 拉取模式工作，平台仅接受
可公网访问的 http(s) 资源地址；本地文件直传需走分片上传通道（本阶段 TODO）。
"""

from pathlib import Path
from typing import Any

from qqbot.framework.errors import QQBotFrameworkError
from qqbot.logging import get_logger

log = get_logger("rich_media")

# 整文件上传大小上限（10MB），超出走分片（TODO）
MAX_WHOLE_FILE_SIZE = 10 * 1024 * 1024

# file_type 取值：1 图片 2 视频 3 语音 4 文件
FILE_TYPES = {1: "图片", 2: "视频", 3: "语音", 4: "文件"}


class RichMediaService:
    """富媒体上传与发送。"""

    def __init__(self, api: Any) -> None:
        self.api = api

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    async def upload_and_send(self, ctx: Any, file_path: str, file_type: int = 1) -> Any:
        """上传并以 msg_type=7 被动回复发送。

        ctx 为 PluginContext（取事件场景与发送通道）。
        """
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法上传富媒体")
        if file_type not in FILE_TYPES:
            raise QQBotFrameworkError(f"未知 file_type：{file_type}（应为 1-4）")

        url = self._resolve_url(file_path)
        event = ctx.event

        if event.message_scene == "c2c":
            media = await self.api.post_c2c_file(
                openid=event.user_openid, file_type=file_type, url=url,
            )
        else:
            media = await self.api.post_group_file(
                group_openid=event.group_openid, file_type=file_type, url=url,
            )

        file_info = media.get("file_info") if isinstance(media, dict) else None
        if not file_info:
            raise QQBotFrameworkError(f"富媒体上传未返回 file_info：{media!r}")
        log.info("富媒体上传完成：type={}({}) ttl={}", file_type, FILE_TYPES[file_type], media.get("ttl"))

        # 被动回复通道发送（自动携带 msg_id + msg_seq）
        return await ctx.framework.sender.reply_media(event, file_info)

    def _resolve_url(self, file_path: str) -> str:
        """解析上传源：http(s) URL 直接使用；本地小文件本阶段不支持直传。"""
        value = str(file_path)
        if value.startswith(("http://", "https://")):
            return value

        path = Path(value)
        if not path.is_file():
            raise QQBotFrameworkError(f"文件不存在：{value}")
        size = path.stat().st_size
        if size > MAX_WHOLE_FILE_SIZE:
            # TODO: 分片上传（upload_prepare -> 分片 PUT -> upload_part_finish -> post_*_file）
            raise QQBotFrameworkError(
                f"文件超过 10MB（{size} 字节），分片上传尚未实现（TODO）：{value}"
            )
        # 平台整文件上传为 URL 拉取模式，无本地二进制通道
        raise QQBotFrameworkError(
            "平台整文件上传仅接受可公网访问的 http(s) URL；"
            "本地文件直传待分片上传阶段实现（TODO）：" + value
        )
