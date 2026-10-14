"""插件上下文：插件唯一能触达框架能力的入口。

插件禁止直接 import botpy；所有能力（回复/主动消息/富媒体/存储/日志）
都经 PluginContext 暴露，并按 plugin.toml 声明的 require 权限做校验。
"""

from typing import Any

from qqbot.framework.normalizer import MessageEvent
from qqbot.logging import get_logger
from qqbot.storage import db as storage_db
from qqbot.storage.kv import KVStore


class PluginContext:
    """一次命令触发产生的插件上下文。

    - event：标准化消息事件
    - framework：框架组件门面（sender / active_service / rich_media / settings 等）
    - declared_permissions：plugin.toml 中 require 声明的能力列表
    - args / raw_content：由 dispatcher 解析后注入
    """

    def __init__(
        self,
        event: MessageEvent,
        framework: Any,
        plugin_name: str,
        declared_permissions: list[str] | None,
    ) -> None:
        self.event = event
        self.framework = framework
        self.plugin_name = plugin_name
        self._declared_permissions = set(declared_permissions or [])
        self.args: list[str] = []
        self.raw_content: str = event.content
        self.kv = KVStore(f"plugin:{plugin_name}", storage_db)
        self.logger = get_logger(f"plugin.{plugin_name}")

    # ---------- 权限 ----------

    def has_permission(self, perm: str) -> bool:
        """插件是否声明了某项能力。"""
        return perm in self._declared_permissions

    def _require(self, perm: str) -> None:
        if not self.has_permission(perm):
            raise PermissionError(
                f"插件 {self.plugin_name} 未声明 {perm} 权限（请在 plugin.toml 的 require 中声明）"
            )

    # ---------- 被动回复（自动携带 msg_id + msg_seq） ----------

    async def reply(self, text: str) -> Any:
        return await self.framework.sender.reply(self.event, text)

    async def reply_markdown(self, md: str) -> Any:
        return await self.framework.sender.reply_markdown(self.event, md)

    async def reply_media(self, file_path: str, file_type: int = 1) -> Any:
        """富媒体被动回复：先上传拿 file_info，再以 msg_type=7 发送。

        file_type: 1 图片 2 视频 3 语音 4 文件。
        """
        return await self.framework.rich_media.upload_and_send(self, file_path, file_type)

    async def typing(self, input_second: int = 10) -> Any:
        """单聊「输入中」状态（msg_type=6，仅 C2C 支持）。"""
        if self.event.message_scene != "c2c":
            self.logger.warning("typing 仅支持单聊场景，已忽略")
            return None
        api = self.framework.sender.api
        if api is None:
            raise RuntimeError("BotAPI 尚未注入，无法发送输入中状态")
        return await api.post_c2c_message(
            openid=self.event.user_openid,
            msg_type=6,
            input_notify={"input_type": 1, "input_second": input_second},
        )

    # ---------- 主动消息（需权限声明） ----------

    async def send_active(self, target_id: str, text: str, is_group: bool = False) -> Any:
        """发送主动消息。需声明 active_message 权限。"""
        self._require("active_message")
        service = self.framework.active_service
        if is_group:
            return await service.send_group(target_id, text)
        return await service.send_c2c(target_id, text)

    async def wakeup(self, user_openid: str, text: str) -> Any:
        """互动召回消息。需声明 wakeup 权限。"""
        self._require("wakeup")
        return await self.framework.active_service.wakeup(user_openid, text)
