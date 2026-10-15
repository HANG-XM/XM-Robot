"""插件装饰器：把方法标记为命令处理器 / 事件处理器。"""

from collections.abc import Awaitable, Callable

F = Callable[..., Awaitable[None]]


def on_command(
    name: str,
    aliases: list[str] | None = None,
    permission: str = "user",
) -> Callable[[F], F]:
    """声明一个命令处理方法。

    元数据写入函数的 _command_meta 属性，由 loader 扫描注册。
    permission 取值见 plugin/permission.py（user/admin/superuser 等）。
    """

    def decorator(func: F) -> F:
        func._command_meta = {  # type: ignore[attr-defined]
            "name": name,
            "aliases": list(aliases or []),
            "permission": permission,
        }
        return func

    return decorator


def on_event(*events: str) -> Callable[[F], F]:
    """声明一个事件处理方法（可一次订阅多个事件）。

    事件名必须来自 `qqbot.plugin.EVENT_*` 常量；写错会在插件**导入时**直接
    报错（插件被跳过并在日志里说明原因），而不是静默不触发。

    示例：
        @on_event(EVENT_GROUP_MEMBER_ADD)
        async def welcome(self, ctx):
            await ctx.send_group("欢迎新成员～")
    """
    from qqbot.framework.events import ALL_EVENTS

    unknown = [e for e in events if e not in ALL_EVENTS]
    if unknown:
        raise ValueError(f"未知事件名：{unknown}（可用：{list(ALL_EVENTS)}）")
    if not events:
        raise ValueError("on_event 至少要指定一个事件名")

    def decorator(func: F) -> F:
        func._event_meta = {"events": list(events)}  # type: ignore[attr-defined]
        return func

    return decorator
