"""消息分发器：创建回复上下文、发布事件、解析并执行插件命令。"""

import re
from dataclasses import dataclass, replace
from typing import Any

from qqbot.command.parser import parse
from qqbot.framework.bus import EventBus
from qqbot.framework.events import EVENT_INTERACTION_CREATE
from qqbot.framework.normalizer import EVENT_GROUP_AT, MessageEvent
from qqbot.framework.notify import publish_notify
from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.sender import event_scene, reply_credential
from qqbot.logging import get_logger
from qqbot.plugin import permission
from qqbot.plugin.context import PluginContext

log = get_logger("dispatcher")

# 需要回应的互动类型：官方「仅 type=11（消息按钮）和 type=12（快捷菜单）需要调用
# PUT /interactions/{interaction_id} 回应；其他类型（消息反馈 / 清空会话 / 进出故事集 /
# 切换模型 / 授权等）无需回应」。
_INTERACTION_ACK_TYPES = (11, 12)


# 消息开头连续的 @ 段。平台在「接收所有消息」的群里**不剥** @机器人 —— 实测
# content = '<@4CAF125DA82FA9672D47A3C45BF95748> /menu'，事件是
# GROUP_MESSAGE_CREATE，且全程没有 GROUP_AT_MESSAGE_CREATE。
# 形态：'<@' + openid + '>'，@全体成员是 '<@all>'；全库没有 '<@!…>' 形态。
_LEADING_MENTION = re.compile(r"^\s*<@([^>\s]{1,64})>\s*")


def _split_leading_mentions(content: str) -> tuple[list[str], str]:
    """拆出开头连续的 @ 段，返回 (openid 列表, 剥掉该段后的文本)。

    只处理开头。正文中段的 @ 是命令参数（`/mute @某人 10`），剥掉会让 args 错位。
    """
    ids: list[str] = []
    rest = content or ""
    while True:
        m = _LEADING_MENTION.match(rest)
        if not m:
            return ids, rest
        ids.append(m.group(1))
        rest = rest[m.end():]


def _is_bot_mention(oid: str, bot_ids: set[str], mention_ids: set[str]) -> bool:
    """判断被 @ 的 openid 是不是机器人。两条依据任一成立即可。

    1. 平台在 mentions 项里给了 `bot: True`；
    2. 该 openid **不在** mentions 里 —— 人被 @ 一定会进 mentions（要收通知），
       机器人自己不进去。所以「content 里有、mentions 里没有」只可能是机器人
       （或 @全体成员 `<@all>`）。
    """
    return oid in bot_ids or oid not in mention_ids


def _strip_bot_leading_mentions(content: str, event: MessageEvent) -> tuple[str, bool]:
    """剥掉开头的机器人 @ 段，返回 (新文本, 本条是否 @ 了机器人)。

    开头 @ 段里**至少有一个**是机器人时，整段剥掉（含夹在中间的人类 @）——
    这样 `@小梦 @张三 /mute 10` 剥完是 `/mute 10`，目标仍在 `event.mentions` 里。
    一个机器人都没有时原样返回，`@张三 /menu` 不会被误触发。
    """
    ids, rest = _split_leading_mentions(content)
    if not ids:
        return content, False
    bot_ids = set(event.bot_mentions or [])
    mention_ids = set(event.mentions or [])
    at_bot = any(_is_bot_mention(oid, bot_ids, mention_ids) for oid in ids)
    return (rest, True) if at_bot else (content, False)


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
        # a0. 机器人自己发的消息整条丢弃：不建回复上下文、不写库、不发布总线、
        #     不匹配命令。platform 在 author 里给了 bot 标记（实测本机库里就有别的
        #     机器人被当普通消息入库，随后被违禁词扫到）。
        if (event.author or {}).get("bot") is True:
            log.debug("丢弃机器人消息：user={} event={}", event.user_openid, event.event_type)
            return DispatchResult()

        # a1. 判定本条是否 @ 了机器人，并算出「剥掉开头 @ 段」后的文本。
        #     写库与总线仍用原文（只把 at_bot 补进事件），只有命令体用它。
        body, at_bot = _strip_bot_leading_mentions(event.content, event)
        if event.event_type == EVENT_GROUP_AT:
            at_bot = True
        if at_bot:
            log.debug("@ 剥离：{!r} -> {!r}", event.content, body)
        event = replace(event, at_bot=at_bot)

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
        if not self._should_match_command(event, at_bot):
            return DispatchResult()

        parsed = parse(body, self.settings.command_prefix)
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
        # e1. 命中命令后，插件看到的是「无 @机器人、无前缀」的命令体（保留命令名）。
        #     未命中命令的消息走不到这里，也就不会创建副本。
        prefix = self.settings.command_prefix
        command_body = body.strip()
        if prefix and command_body.startswith(prefix):
            command_body = command_body[len(prefix):].lstrip()
        ctx = PluginContext(
            event=replace(event, content=command_body),
            framework=self.framework,
            plugin_name=cmd.plugin_name,
            declared_permissions=declared,
        )
        # PluginContext.__init__ 用 event.content 填 raw_content，而上面传进去的
        # event 已是命令体 —— 补回原文，否则插件再也拿不到平台原文。
        ctx.raw_content = event.content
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
        主动消息送达状态 / 按钮互动）到插件事件钩子。

        与 `dispatch` 的区别：这类事件没有 msg_id，默认不能用 `ctx.reply()`。
        但**带 `event_id` 的事件可以**（官方「msg_id 与 event_id 二选一」）——
        所以这里也会为它们建立被动回复上下文（见下方 a2）。
        """
        # a. 发布到总线（与 message.received 同构，供后续推送/观察）
        await self.bus.publish("event.received", event)

        # a2. 事件型被动回复凭据：官方支持 INTERACTION_CREATE / GROUP_ADD_ROBOT /
        #     GROUP_MSG_RECEIVE（群）、INTERACTION_CREATE / C2C_MSG_RECEIVE /
        #     FRIEND_ADD（单聊）用 event_id 替代 msg_id 做被动回复 ——
        #     这条通道不吃主动消息频控，也不需要 active_message 权限。
        credential = reply_credential(event)
        if credential:
            self.reply_manager.create_context(credential, event.event_type, event_scene(event))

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
            failed = False
            try:
                await hook.handler(ctx)
            except Exception as e:
                failed = True
                # 与命令一致：插件异常只记录 + 发通知，不影响其他订阅者
                log.exception(
                    "插件事件处理异常：plugin={} event={}", hook.plugin_name, event.event_type
                )
                await publish_notify(
                    self.bus, "plugin_error", "插件执行异常",
                    f"{hook.plugin_name}@{event.event_type}: {e!r}",
                )
            finally:
                await self._ensure_interaction_acked(ctx, event, failed=failed)

    async def _ensure_interaction_acked(self, ctx: PluginContext, event: Any, *, failed: bool) -> None:
        """按钮互动的**兜底回应**。

        官方原文：「收到事件后需调用 PUT /interactions/{interaction_id} 接口回应，
        **否则客户端会一直 loading 直到超时**」。插件忘了回应，用户看到的就是一个
        永远转圈的按钮 —— 这是「静默失败」的界面版。所以框架在 handler 返回后补一次，
        并记 warning 让插件作者能发现。

        兜底**不走权限门**（这是框架行为，不是插件的显式动作），无权限门实现见
        `PluginContext._respond_interaction`。
        """
        if getattr(event, "event_type", None) != EVENT_INTERACTION_CREATE:
            return
        if getattr(event, "interaction_type", None) not in _INTERACTION_ACK_TYPES:
            return
        if ctx.interaction_responded:
            return
        if not getattr(event, "event_id", None):
            return
        log.warning(
            "插件未回应互动事件，框架兜底回应：plugin={} type={} event_id={}",
            ctx.plugin_name, event.interaction_type, event.event_id,
        )
        try:
            await ctx._respond_interaction(1 if failed else 0)
        except Exception:
            # 兜底失败不能再抛：它已经在 plugin 异常处理的 finally 里
            log.exception("兜底回应互动事件失败：event_id={}", event.event_id)

    def _should_match_command(self, event: MessageEvent, at_bot: bool = False) -> bool:
        """根据 command_prefix 与 no_prefix 配置判断是否尝试匹配命令。

        at_bot：本条消息是否 @ 了机器人（由 dispatch 在剥离 @ 段时判定）。
        不能用 `event_type == GROUP_AT_MESSAGE_CREATE` 替代 —— 开了全量的群里，
        @机器人 只推 GROUP_MESSAGE_CREATE，那个判断永远为假，`no_prefix.group_at`
        就成了死配置。
        """
        prefix = self.settings.command_prefix
        # 有前缀：始终尝试匹配（parser 会过滤非前缀消息）
        if prefix:
            return True

        no_prefix = self.settings.no_prefix
        # 私聊
        if event.message_scene == "c2c":
            return no_prefix.private

        # 群聊：先看有没有 @ 机器人，再看「全量里不带 @ 的裸指令」
        if at_bot:
            return no_prefix.group_at
        if event.event_type in (EVENT_GROUP_AT, "GROUP_MESSAGE_CREATE"):
            return no_prefix.group_all
        return False
