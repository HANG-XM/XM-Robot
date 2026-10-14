"""echo 示例插件：复读用户发送的内容。"""

from qqbot.plugin import Plugin, on_command


class EchoPlugin(Plugin):
    @on_command("echo", aliases=["复读"])
    async def echo(self, ctx) -> None:
        text = " ".join(ctx.args) or "你在说什么"
        await ctx.reply(text)
