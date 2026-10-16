"""group_admin_demo 示例插件：入群自动审批 + 禁言 + 撤回消息演示。

演示框架的群管理能力：
- join_approval：ctx.approve_join_request() / ctx.decline_join_request()
- mute：ctx.mute_member() / ctx.unmute_member() / ctx.get_mute_setting()
- recall：ctx.recall_message()

命令（admin 级，需把测试 QQ 号加进配置的 superusers）：
- /mute [分钟] [@某人]  缺省禁言发送者本人（自我演示最安全）
- /unmute [@某人]       解除禁言
- /muteinfo             查询当前群禁言状态
- /recall               撤回触发本命令的那条消息

注意：官方约束 —— 机器人需群管理员身份；禁言最长 30 天；只能禁言普通成员；
撤回仅限 2 分钟内的消息（群聊下管理员可撤成员消息，单聊下只能撤机器人自己发的）。
"""

from qqbot.framework.events import EVENT_GROUP_JOIN_REQUEST
from qqbot.logging import get_logger
from qqbot.plugin import GroupAdminError, Plugin, RecallError, on_command, on_event

log = get_logger("plugin.group_admin_demo")


def _cfg_str(ctx, key: str, default: str) -> str:
    """读配置并转字符串（界面保存回来的 KV 值可能带类型变化）。"""
    value = ctx.config.get(key, default)
    return default if value is None else str(value)


class GroupAdminDemoPlugin(Plugin):
    # ---------- 入群审批 ----------

    @on_event(EVENT_GROUP_JOIN_REQUEST)
    async def on_join_request(self, ctx) -> None:
        auto = _cfg_str(ctx, "auto_approve", "off")
        username = getattr(ctx.event, "username", None) or "有人"
        try:
            if auto == "approve":
                await ctx.approve_join_request()
                log.info("已自动通过入群申请：{}", username)
                return
            if auto == "decline":
                reason = _cfg_str(ctx, "reject_reason", "")
                blacklist = _cfg_str(ctx, "blacklist", "false").lower() == "true"
                await ctx.decline_join_request(reason=reason or None, blacklist=blacklist)
                log.info("已自动拒绝入群申请：{}", username)
                return
        except GroupAdminError as e:
            log.error("入群自动审批失败，已放弃本次申请：{}", e)
            return
        # 未开启自动审批：主动消息通知群，人工去 QQ 里处理（需 active_message）
        await ctx.send_group(f"📢 {username} 申请入群，请管理员处理")

    # ---------- 禁言命令 ----------

    @on_command("mute", aliases=["禁言"], permission="admin")
    async def mute_cmd(self, ctx) -> None:
        """/mute [分钟] [@某人]：缺省禁言发送者本人。"""
        try:
            minutes = int(_cfg_str(ctx, "default_mute_minutes", "10"))
        except ValueError:
            minutes = 10
        for token in ctx.args:
            if token.isdigit():
                minutes = int(token)
                break
        target = None
        mentions = getattr(ctx.event, "mentions", None) or []
        if mentions:
            target = mentions[0]
        try:
            await ctx.mute_member(member_openid=target, minutes=minutes)
        except (ValueError, GroupAdminError) as e:
            await ctx.reply(f"禁言失败：{e}")
            return
        who = "你" if target is None else "目标成员"
        await ctx.reply(f"已禁言 {who} {minutes} 分钟")

    @on_command("unmute", aliases=["解禁"], permission="admin")
    async def unmute_cmd(self, ctx) -> None:
        """/unmute [@某人]：缺省解除发送者本人。"""
        target = None
        mentions = getattr(ctx.event, "mentions", None) or []
        if mentions:
            target = mentions[0]
        try:
            await ctx.unmute_member(member_openid=target)
        except GroupAdminError as e:
            await ctx.reply(f"解除禁言失败：{e}")
            return
        await ctx.reply("已解除禁言")

    @on_command("muteinfo", aliases=["禁言查询"], permission="admin")
    async def muteinfo_cmd(self, ctx) -> None:
        """/muteinfo：查询当前群禁言状态。"""
        try:
            setting = await ctx.get_mute_setting()
        except GroupAdminError as e:
            await ctx.reply(f"查询失败：{e}")
            return
        rule = (setting or {}).get("global_rule") or {}
        members = (setting or {}).get("members") or []
        mode = rule.get("mode", "none")
        await ctx.reply(f"全员禁言模式：{mode}；禁言中成员：{len(members)} 人")

    # ---------- 撤回命令 ----------

    @on_command("recall", aliases=["撤回"], permission="admin")
    async def recall_cmd(self, ctx) -> None:
        """/recall：撤回触发本命令的那条消息（群聊下需机器人为群管理员）。"""
        try:
            await ctx.recall_message()
        except RecallError as e:
            await ctx.reply(f"撤回失败：{e}")
            return
        await ctx.reply("已撤回上一条消息")
