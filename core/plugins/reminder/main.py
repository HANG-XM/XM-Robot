"""reminder 示例插件：/remind <秒> <内容>，到点主动提醒。"""

from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from qqbot.logging import get_logger
from qqbot.plugin import Plugin, on_command

log = get_logger("plugin.reminder")


class ReminderPlugin(Plugin):
    async def on_load(self, framework) -> None:
        # APScheduler 需在事件循环内创建；on_load 由框架在循环内调用
        self.scheduler = AsyncIOScheduler()
        self.scheduler.start()
        log.info("reminder 调度器已启动")

    async def on_unload(self) -> None:
        scheduler = getattr(self, "scheduler", None)
        if scheduler is not None:
            scheduler.shutdown(wait=False)
            log.info("reminder 调度器已停止")

    @on_command("remind", aliases=["提醒"], permission="user")
    async def remind(self, ctx) -> None:
        """/remind <秒> <内容>：被动回复确认，到点主动消息提醒。"""
        if len(ctx.args) < 2 or not ctx.args[0].isdigit():
            await ctx.reply("用法：/remind <秒> <内容>")
            return
        seconds = int(ctx.args[0])
        if seconds <= 0:
            await ctx.reply("秒数必须大于 0")
            return
        text = " ".join(ctx.args[1:])
        user_openid = ctx.event.user_openid
        run_at = datetime.now() + timedelta(seconds=seconds)

        self.scheduler.add_job(
            _fire_reminder,
            trigger="date",
            run_date=run_at,
            args=[ctx.framework, user_openid, text],
        )
        await ctx.reply(f"好的，{seconds} 秒后提醒你：{text}")


async def _fire_reminder(framework, user_openid: str, text: str) -> None:
    """定时任务入口：主动消息发送提醒。"""
    try:
        await framework.active_service.send_c2c(user_openid, f"⏰ 提醒：{text}")
    except Exception as e:
        log.error("提醒发送失败：user={} err={!r}", user_openid, e)
