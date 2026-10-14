"""插件装饰器：把方法标记为命令处理器。"""

from collections.abc import Awaitable, Callable


def on_command(
    name: str,
    aliases: list[str] | None = None,
    permission: str = "user",
) -> Callable[[Callable[..., Awaitable[None]]], Callable[..., Awaitable[None]]]:
    """声明一个命令处理方法。

    元数据写入函数的 _command_meta 属性，由 loader 扫描注册。
    permission 取值见 plugin/permission.py（user/admin/superuser 等）。
    """

    def decorator(func: Callable[..., Awaitable[None]]) -> Callable[..., Awaitable[None]]:
        func._command_meta = {  # type: ignore[attr-defined]
            "name": name,
            "aliases": list(aliases or []),
            "permission": permission,
        }
        return func

    return decorator
