"""命令注册表：插件命令的统一登记与查询。"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from qqbot.logging import get_logger

log = get_logger("command.registry")


@dataclass
class Command:
    """一条已注册的命令。"""

    name: str
    aliases: list[str]
    handler: Callable[..., Awaitable[None]]
    plugin_name: str
    permission: str = "user"


@dataclass
class CommandRegistry:
    """命令注册表：命令名/别名 -> Command。"""

    _commands: dict[str, Command] = field(default_factory=dict)

    def register(
        self,
        name: str,
        aliases: list[str] | None,
        handler: Callable[..., Awaitable[None]],
        plugin_name: str,
        permission: str = "user",
    ) -> Command:
        """注册命令；命令名与别名均小写归一，冲突时覆盖并告警。"""
        cmd = Command(
            name=name,
            aliases=list(aliases or []),
            handler=handler,
            plugin_name=plugin_name,
            permission=permission,
        )
        for key in [name, *cmd.aliases]:
            k = key.lower()
            if k in self._commands:
                old = self._commands[k]
                log.warning(
                    "命令冲突，覆盖注册：{}（原插件 {} -> 新插件 {}）",
                    key, old.plugin_name, plugin_name,
                )
            self._commands[k] = cmd
        return cmd

    def find(self, name: str) -> Command | None:
        """按命令名或别名查找。"""
        if not name:
            return None
        return self._commands.get(name.lower())

    def list_all(self) -> list[Command]:
        """列出全部命令（按命令对象去重）。"""
        seen: dict[int, Command] = {}
        for cmd in self._commands.values():
            seen[id(cmd)] = cmd
        return list(seen.values())

    def unregister_plugin(self, plugin_name: str) -> int:
        """注销某插件的全部命令（reload/disable 时使用），返回注销数量。"""
        keys = [k for k, cmd in self._commands.items() if cmd.plugin_name == plugin_name]
        for k in keys:
            del self._commands[k]
        return len(keys)
