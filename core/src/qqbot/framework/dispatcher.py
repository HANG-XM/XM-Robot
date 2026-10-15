"""消息分发器：创建回复上下文、发布事件、解析并执行插件命令。"""

from dataclasses import dataclass
from typing import Any

from qqbot.command.parser import parse
from qqbot.framework.bus import EventBus
from qqbot.framework.normalizer import MessageEvent
from qqbot.framework.notify import publish_notify
from qqbot.framework.reply_manager import ReplyManager
from qqbot.logging import get_logger
from qqbot.plugin import permission
from qqbot.plugin.context import PluginContext

log = get_logger("dispatcher")


@dataclass
class DispatchResult:
    """一次分发的结果。

    matched：执行的命令名（未命中命令为 None）
    sent：**命令处理器是否执行成功**（= handler 未抛异常）。注意它**不代表「消息已送达 QQ」**：
          插件 handler 内部是否真的发出去了、发了几条，这里看不到；
          「发送失败」在 handler 里被 try/except 吃掉后，这里仍会是 True。
    error：失败原因（权限不足 / 插件已禁用 / 插件异常等），成功或未命中时为 None
    """

    matched: str | None = None
    sent: bool = False
    error: str | None = None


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

    async def dispatch(self, event: MessageEvent) -> DispatchResult:
        """分发消息事件，返回 DispatchResult（含命中命令、执行状态与失败原因）。"""
        # a. 创建被动回复上下文（决定该 msg_id 的可用次数与有效期）
        self.reply_manager.create_context(event.msg_id, event.event_type, event.message_scene)

        # b. 写入 messages 表（历史回填数据源；DB 未初始化/写库失败不影响分发）
        try:
            from qqbot.storage import models as storage_models
            from qqbot.storage.db import get_session

            with get_session() as session:
                session.add(storage_models.Message(
                    msg_id=event.msg_id,
                    event_type=event.event_type,
                    user_openid=event.user_openid,
                    group_openid=event.group_openid,
                    content=event.content,
                    message_type=event.message_type,
                    timestamp=event.timestamp,
                ))
                session.commit()
        except Exception:
            log.warning("消息写库失败（不影响分发）", exc_info=True)

        # c. 发布到总线（WebSocket 推送器订阅 message.received）
        await self.bus.publish("message.received", event)

        # d. 按规则判断是否尝试匹配命令
        if self.plugin_manager is None or self.settings is None:
            return DispatchResult()
        if not self._should_match_command(event):
            return DispatchResult()

        parsed = parse(event.content, self.settings.command_prefix)
        if parsed is None:
            return DispatchResult()
        name, args = parsed

        cmd = self.plugin_manager.command_registry.find(name)
        if cmd is None:
            log.debug("未匹配的命令：{}", name)
            return DispatchResult()
        if not self.plugin_manager.is_enabled(cmd.plugin_name):
            log.info("插件已禁用，跳过命令：plugin={} command={}", cmd.plugin_name, name)
            return DispatchResult(error=f"插件已禁用：{cmd.plugin_name}")

        # e. 构造插件上下文
        plugin = self.plugin_manager.plugins.get(cmd.plugin_name)
        declared = getattr(plugin, "permissions", []) if plugin else []
        ctx = PluginContext(
            event=event,
            framework=self.framework,
            plugin_name=cmd.plugin_name,
            declared_permissions=declared,
        )
        ctx.args = args
        # 注入插件配置（toml 默认值 + KV 覆盖，由 PluginManager 合并）
        ctx.config = plugin.config if plugin is not None else {}

        # f. 权限检查：不足时回复提示（回复失败静默，避免二次异常）
        if not permission.check(event.user_openid, cmd.permission, self.settings):
            log.warning(
                "命令权限不足：user={} command={} 需要 {}",
                event.user_openid, name, cmd.permission,
            )
            try:
                await ctx.reply("权限不足，无法执行该命令")
            except Exception:
                log.debug("权限不足提示回复失败", exc_info=True)
            return DispatchResult(error="权限不足")

        # g. 执行命令处理器：插件异常仅记录，不崩溃主流程
        try:
            await cmd.handler(ctx)
        except Exception as e:
            log.exception("插件命令执行异常：plugin={} command={}", cmd.plugin_name, name)
            await publish_notify(self.bus, "plugin_error", "插件执行异常", f"{cmd.plugin_name}/{name}: {e!r}")
            return DispatchResult(matched=cmd.name, sent=False, error=str(e))
        return DispatchResult(matched=cmd.name, sent=True)

    async def dispatch_event(self, event: Any) -> None:
        """分发**非消息事件**（群成员进出 / 机器人入退群 / 申请加群 / 好友变化 /
        主动消息送达状态）到插件事件钩子。

        与 `dispatch` 的区别：这类事件没有 msg_id → 插件不能被动回复，
        只能用 `ctx.send_group()` / `ctx.send_user()`（需声明 active_message）。
        """
        # a. 发布到总线（与 message.received 同构，供后续推送/观察）
        await self.bus.publish("event.received", event)

        # b. 分发给订阅了该事件的插件
        if self.plugin_manager is None:
            return
        for hook in self.plugin_manager.find_event_handlers(event.event_type):
            if not self.plugin_manager.is_enabled(hook.plugin_name):
                log.debug(
                    "插件已禁用，跳过事件：plugin={} event={}",
                    hook.plugin_name, event.event_type,
                )
                continue
            plugin = self.plugin_manager.plugins.get(hook.plugin_name)
            ctx = PluginContext(
                event=event,
                framework=self.framework,
                plugin_name=hook.plugin_name,
                declared_permissions=getattr(plugin, "permissions", []) if plugin else [],
            )
            ctx.config = plugin.config if plugin is not None else {}
            try:
                await hook.handler(ctx)
            except Exception as e:
                # 与命令一致：插件异常只记录 + 发通知，不影响其他订阅者
                log.exception(
                    "插件事件处理异常：plugin={} event={}", hook.plugin_name, event.event_type
                )
                await publish_notify(
                    self.bus, "plugin_error", "插件执行异常",
                    f"{hook.plugin_name}@{event.event_type}: {e!r}",
                )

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
