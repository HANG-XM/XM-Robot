"""插件体系公共入口：Plugin 基类、装饰器与事件名常量。

插件只从这里导入（不要直接 import botpy，也不要深入框架内部模块）：

    from qqbot.plugin import Plugin, on_command, on_event, EVENT_GROUP_MEMBER_ADD

    class EchoPlugin(Plugin):
        @on_command("echo", aliases=["复读"])
        async def echo(self, ctx):
            await ctx.reply(" ".join(ctx.args))

        @on_event(EVENT_GROUP_MEMBER_ADD)
        async def welcome(self, ctx):
            await ctx.send_group("欢迎新成员～")
"""

from qqbot.framework.events import (
    ALL_EVENTS,
    EVENT_C2C_MSG_RECEIVE,
    EVENT_C2C_MSG_REJECT,
    EVENT_FRIEND_ADD,
    EVENT_FRIEND_DEL,
    EVENT_GROUP_ADD_ROBOT,
    EVENT_GROUP_DEL_ROBOT,
    EVENT_GROUP_JOIN_REQUEST,
    EVENT_GROUP_MEMBER_ADD,
    EVENT_GROUP_MEMBER_QUIT,
    EVENT_GROUP_MSG_RECEIVE,
    EVENT_GROUP_MSG_REJECT,
    EVENT_INTERACTION_CREATE,
    EVENT_LABELS,
    BotEvent,
)
from qqbot.framework.keyboard import build_keyboard
from qqbot.framework.card import build_card
from qqbot.framework.text_tags import AT_EVERYONE, at_user, cmd_input
from qqbot.plugin.decorators import on_command, on_event
from qqbot.framework.errors import (
    ActivePermissionError,
    ActiveQuotaExceededError,
    GroupAdminError,
    InteractionError,
    QQBotFrameworkError,
    RecallError,
    ReplyExhaustedError,
    WakeupIntervalError,
)


class Plugin:
    """插件基类。

    生命周期钩子（均为可选实现）：
    - on_load(framework)：插件加载/热重载完成后调用（事件循环内）
    - on_unload()：插件卸载/热重载前调用

    元数据由 loader 从 plugin.toml 读取后填充：name/version/description/
    permissions/config/config_schema；events 由 loader 扫描 `@on_event` 后填充。
    """

    name: str = ""
    version: str = ""
    description: str = ""
    permissions: list[str] = []
    commands: list[str] = []
    events: list[str] = []
    config: dict = {}
    # plugin.toml [config.schema]：配置页表单说明（loader 填充；插件一般不读）
    config_schema: dict = {}

    async def on_load(self, framework) -> None:
        """插件加载完成钩子（框架组件经 framework 访问）。"""

    async def on_unload(self) -> None:
        """插件卸载钩子（释放定时器、连接等资源）。"""


__all__ = [
    "Plugin",
    "on_command",
    "on_event",
    "BotEvent",
    "build_keyboard",
    "build_card",
    "at_user",
    "AT_EVERYONE",
    "cmd_input",
    "QQBotFrameworkError",
    "ReplyExhaustedError",
    "ActivePermissionError",
    "ActiveQuotaExceededError",
    "WakeupIntervalError",
    "GroupAdminError",
    "InteractionError",
    "RecallError",
    "ALL_EVENTS",
    "EVENT_LABELS",
    "EVENT_GROUP_ADD_ROBOT",
    "EVENT_GROUP_DEL_ROBOT",
    "EVENT_FRIEND_ADD",
    "EVENT_FRIEND_DEL",
    "EVENT_GROUP_JOIN_REQUEST",
    "EVENT_GROUP_MSG_RECEIVE",
    "EVENT_GROUP_MSG_REJECT",
    "EVENT_C2C_MSG_RECEIVE",
    "EVENT_C2C_MSG_REJECT",
    "EVENT_GROUP_MEMBER_ADD",
    "EVENT_GROUP_MEMBER_QUIT",
    "EVENT_INTERACTION_CREATE",
]
