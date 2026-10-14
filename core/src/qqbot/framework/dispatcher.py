"""消息分发器：创建回复上下文、发布事件、解析并执行插件命令。"""

from typing import Any

from qqbot.command.parser import parse
from qqbot.framework.bus import EventBus
from qqbot.framework.normalizer import MessageEvent
from qqbot.framework.reply_manager import ReplyManager
from qqbot.logging import get_logger
from qqbot.plugin import permission
from qqbot.plugin.context import PluginContext

log = get_logger("dispatcher")


class Dispatcher:
    """消息分发器。

    持有 bus、reply_manager、plugin_manager（阶段三注入）、settings。
    framework 属性由 app 组装完成后反注（用于构造 PluginContext）。
    """

    def __init__(
        self,
        bus: EventBus,
        reply_manager: ReplyManager,
        plugin_manager: Any = None,
        settings: Any = None,
    ) -> None:
        self.bus = bus
        self.reply_manager = reply_manager
        self.plugin_manager = plugin_manager
        self.settings = settings
        self.framework: Any = None

    async def dispatch(self, event: MessageEvent) -> str | None:
        """分发消息事件，返回执行的命令名（未命中命令返回 None）。"""
        # a. 创建被动回复上下文（决定该 msg_id 的可用次数与有效期）
        self.reply_manager.create_context(event.msg_id, event.event_type, event.message_scene)

        # b. 发布到总线（WebSocket 推送器订阅 message.received）
        await self.bus.publish("message.received", event)

        # c. 按规则判断是否尝试匹配命令
        if self.plugin_manager is None or self.settings is None:
            return None
        if not self._should_match_command(event):
            return None

        parsed = parse(event.content, self.settings.command_prefix)
        if parsed is None:
            return None
        name, args = parsed

        cmd = self.plugin_manager.command_registry.find(name)
        if cmd is None:
            log.debug("未匹配的命令：{}", name)
            return None
        if not self.plugin_manager.is_enabled(cmd.plugin_name):
            log.info("插件已禁用，跳过命令：plugin={} command={}", cmd.plugin_name, name)
            return None

        # d. 构造插件上下文
        plugin = self.plugin_manager.plugins.get(cmd.plugin_name)
        declared = getattr(plugin, "permissions", []) if plugin else []
        ctx = PluginContext(
            event=event,
            framework=self.framework,
            plugin_name=cmd.plugin_name,
            declared_permissions=declared,
        )
        ctx.args = args

        # e. 权限检查：不足时回复提示（回复失败静默，避免二次异常）
        if not permission.check(event.user_openid, cmd.permission, self.settings):
            log.warning(
                "命令权限不足：user={} command={} 需要 {}",
                event.user_openid, name, cmd.permission,
            )
            try:
                await ctx.reply("权限不足，无法执行该命令")
            except Exception:
                log.debug("权限不足提示回复失败", exc_info=True)
            return None

        # f. 执行命令处理器：插件异常仅记录，不崩溃主流程
        try:
            await cmd.handler(ctx)
        except Exception as e:
            log.exception("插件命令执行异常：plugin={} command={}", cmd.plugin_name, name)
            await self.bus.publish("notify", {
                "kind": "plugin_error",
                "title": "插件执行异常",
                "detail": f"{cmd.plugin_name}/{name}: {e!r}",
            })
        return cmd.name

    def _should_match_command(self, event: MessageEvent) -> bool:
        """根据 command_prefix 与 no_prefix 配置判断是否尝试匹配命令。"""
        prefix = self.settings.command_prefix
        # 有前缀：始终尝试匹配（parser 会过滤非前缀消息）
        if prefix:
            return True

        no_prefix = self.settings.no_prefix
        # 私聊
        if event.message_scene == "c2c":
            return no_prefix.private

        # 群聊
        if event.event_type == "GROUP_AT_MESSAGE_CREATE":
            return no_prefix.group_at
        if event.event_type == "GROUP_MESSAGE_CREATE":
            return no_prefix.group_all
        return False
