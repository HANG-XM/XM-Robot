"""插件体系公共入口：Plugin 基类与 on_command 装饰器。

插件写法示例：

    from qqbot.plugin import Plugin, on_command

    class EchoPlugin(Plugin):
        @on_command("echo", aliases=["复读"])
        async def echo(self, ctx):
            await ctx.reply(" ".join(ctx.args))
"""

from qqbot.plugin.decorators import on_command


class Plugin:
    """插件基类。

    生命周期钩子（均为可选实现）：
    - on_load(framework)：插件加载/热重载完成后调用（事件循环内）
    - on_unload()：插件卸载/热重载前调用

    name/version/description/permissions/config 等元数据由 loader 从
    plugin.toml 读取后填充到实例上。
    """

    name: str = ""
    version: str = ""
    description: str = ""
    permissions: list[str] = []
    commands: list[str] = []
    config: dict = {}

    async def on_load(self, framework) -> None:
        """插件加载完成钩子（框架组件经 framework 访问）。"""

    async def on_unload(self) -> None:
        """插件卸载钩子（释放定时器、连接等资源）。"""


__all__ = ["Plugin", "on_command"]
