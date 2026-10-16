"""button_demo 示例插件：消息按钮（内嵌键盘）演示。

演示两件事，缺一不可：

1. **发带按钮的消息** —— `ctx.reply_buttons()`（内部 `qqbot.plugin.build_keyboard()`）；
2. **处理按钮点击** —— `@on_event(EVENT_INTERACTION_CREATE)` + `ctx.respond_interaction()`。

命令（user 级，任何人可用）：
- `/menu`    发一条菜单（按钮是 type=2「指令按钮」：点击后在输入框插入指令）
- `/signin`  菜单按钮点出来的指令（演示「按钮 → 指令 → 普通命令」这条链）
- `/help`    同上
- `/cbmenu`  发一条「回调按钮」（type=1：点击后推事件，而不是插入指令）

**部署前必读三条平台约束**：

1. **type=11（消息按钮）/ 12（快捷菜单）必须 3 秒内回应**，官方原文是「否则客户端会
   一直 loading 直到超时」，且**同一 interaction_id 只能回应一次** →
   所以这个插件的写法是「**先回应，再做别的**」。
2. **订阅 `EVENT_INTERACTION_CREATE` 会收到 type 11~20 的全谱**（消息反馈 / 清空会话 /
   进出故事集 / 切换模型 / 用户授权 / 群授权 / 群授权状态）→ 必须先过滤类型。
3. 群聊场景的按钮点击事件**通常不带 `button_id` 和 `message_id`**（官方群聊示例只给
   `button_data`）—— 不要假设它们一定有值。

另外：`ctx.reply()` 在这里走的是 **event_id 被动通道**（官方：「event_id 与 msg_id
二选一，支持 INTERACTION_CREATE」），因此**不吃主动消息频控**，也不需要声明
`active_message` 权限 —— 这是按钮回复应当优先走的路径。
"""

from qqbot.framework.events import EVENT_INTERACTION_CREATE
from qqbot.logging import get_logger
from qqbot.plugin import InteractionError, Plugin, on_command, on_event

log = get_logger("plugin.button_demo")


class ButtonDemoPlugin(Plugin):
    # ---------- 发按钮 ----------

    @on_command("menu", aliases=["菜单"], permission="user")
    async def menu_cmd(self, ctx) -> None:
        """发一条带「指令按钮」的菜单。

        type=2（指令按钮）是最省事的按钮：点击后在输入框插入 `@bot <data>`，
        用户按下发送就变成一条普通消息 —— **不依赖交互事件链路**。
        """
        signin = str(ctx.config.get("signin_label") or "签到")
        help_label = str(ctx.config.get("help_label") or "帮助")
        await ctx.reply_buttons(
            "## 小助手菜单\n\n点下面的按钮即可，不用手打指令。",
            [
                [{"label": signin, "data": "/signin"}, {"label": help_label, "data": "/help"}],
            ],
        )

    @on_command("cbmenu", aliases=["回调菜单"], permission="user")
    async def cbmenu_cmd(self, ctx) -> None:
        """发一条带「回调按钮」的消息（type=1）。

        与上面的指令按钮相反：点击**不会**往输入框插东西，而是给机器人推一条
        `INTERACTION_CREATE` 事件 —— 适合「点一下就让机器人做点事」的场景。
        `style=1` 是蓝色线框（官方 render_data.style：0 灰框 / 1 蓝框 / 3 白底红字 /
        4 蓝底白字）。
        """
        await ctx.reply_buttons(
            "回调按钮演示：点一下，机器人会收到事件并回复你。",
            [[{"label": "点我", "data": "hello", "type": 1, "style": 1}]],
        )

    # ---------- 按钮点出来的指令 ----------

    @on_command("signin", aliases=["签到"], permission="user")
    async def signin_cmd(self, ctx) -> None:
        """`/menu` 里那个「签到」按钮点出来执行的命令。"""
        await ctx.reply("✅ 签到成功（示例数据，没有真的记账）")

    @on_command("help", aliases=["帮助"], permission="user")
    async def help_cmd(self, ctx) -> None:
        """`/menu` 里那个「帮助」按钮点出来执行的命令。"""
        await ctx.reply("可用指令：/menu 打开菜单，/cbmenu 演示回调按钮，/help 本帮助")

    # ---------- 处理按钮点击 ----------

    @on_event(EVENT_INTERACTION_CREATE)
    async def on_button_click(self, ctx) -> None:
        """处理按钮点击（INTERACTION_CREATE）。

        订阅这个事件会收到 **type 11~20 的全谱**，所以第一件事就是过滤类型 ——
        官方只要求回应 11（消息按钮）和 12（快捷菜单），其余不用回应。
        """
        if getattr(ctx.event, "interaction_type", None) != 11:
            return

        # ★ 先回应：官方窗口 3 秒，且同一 interaction_id 只能回应一次。
        #   回应(code=0) 只是「确认收到」，之后可以继续做任何事。
        try:
            await ctx.respond_interaction(0)
        except InteractionError as e:
            # 回应失败就没有第二次机会了（同一 id 只能回应一次，超时后失效），
            # 记日志即可 —— 用户侧表现为按钮一直转圈。
            log.error("回应按钮点击失败：{}", e)
            return

        data = getattr(ctx.event, "button_data", None) or "(无 data)"
        # 回应之后才做其他事。ctx.reply 走 event_id 被动通道：
        # 不吃主动消息频控，也不需要 active_message 权限。
        await ctx.reply(f"收到按钮点击：`{data}`")
