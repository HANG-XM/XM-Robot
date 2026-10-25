"""QQ 客户端：botpy.Client 子类，接收平台事件并转交 Dispatcher。"""

import botpy
from botpy.http import Route

from qqbot.framework.events import (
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
    BotEventNormalizer,
)
from qqbot.framework.normalizer import EventNormalizer
from qqbot.logging import get_logger

log = get_logger("client")

# 域名确认：自 2026-08-10 官方所有接口统一为 api.bot.qq.com。
# qq-botpy-v2 1.0.2 的 Route.DOMAIN 已是该值，无需覆盖 base_url；
# 若未来 botpy 回退到旧域名，需在此显式覆盖并告警。
_DOMAIN = Route.DOMAIN
_DOMAIN_OK = _DOMAIN == "api.bot.qq.com"


class QQBotClient(botpy.Client):
    """QQ 机器人客户端（WebSocket 模式）。

    注意：必须在事件循环内构造（botpy 会绑定当前运行中的事件循环）。
    """

    def __init__(self, dispatcher, **kwargs) -> None:
        super().__init__(**kwargs)
        self.dispatcher = dispatcher
        # 构造时确认实际请求域名（在日志初始化之后输出）
        if _DOMAIN_OK:
            log.info("QQ API 请求域名确认：https://{}（沙箱：{}）", _DOMAIN, Route.SANDBOX_DOMAIN)
        else:
            log.warning("botpy 请求域名非官方新域名：{}，需要覆盖 base_url！", _DOMAIN)

    async def on_ready(self):
        name = self.robot.name if self.robot else "(未知)"
        log.info("Bot ready：机器人 [{}] 已连接到 QQ 平台", name)
        await self.dispatcher.bus.publish("status.changed", {"status": "ready", "bot_name": name})

    async def on_error(self, event_method: str, *args, **kwargs) -> None:
        # 覆盖默认实现（traceback.print_exc 会污染 stdout），统一走 loguru(stderr)
        log.exception("事件处理异常：{}", event_method)

    async def on_c2c_message_create(self, message):
        # 逐消息日志一律 DEBUG：忙碌大群每秒 2~3 条，INFO 级会把日志页刷成
        # 「同样的行重复几十次」（消息本身已入库，消息页可见）
        log.debug("收到单聊消息：msg_id={} 内容={}", message.id, (message.content or "")[:50])
        await self.dispatcher.dispatch(EventNormalizer.from_c2c(message))

    async def on_group_at_message_create(self, message):
        log.debug(
            "收到群聊@消息：群={} msg_id={} 内容={}",
            message.group_openid, message.id, (message.content or "")[:50],
        )
        await self.dispatcher.dispatch(EventNormalizer.from_group_at(message))

    async def on_group_message_create(self, message):
        log.debug(
            "收到群聊消息（全量）：群={} msg_id={} 内容={}",
            message.group_openid, message.id, (message.content or "")[:50],
        )
        await self.dispatcher.dispatch(EventNormalizer.from_group(message))

    # ---------- 群 / 好友管理事件（Intents.public_messages） ----------

    async def on_group_add_robot(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_ADD_ROBOT, BotEventNormalizer.from_group_manage(event, EVENT_GROUP_ADD_ROBOT)
        )

    async def on_group_del_robot(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_DEL_ROBOT, BotEventNormalizer.from_group_manage(event, EVENT_GROUP_DEL_ROBOT)
        )

    async def on_group_msg_receive(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_MSG_RECEIVE,
            BotEventNormalizer.from_group_manage(event, EVENT_GROUP_MSG_RECEIVE),
        )

    async def on_group_msg_reject(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_MSG_REJECT,
            BotEventNormalizer.from_group_manage(event, EVENT_GROUP_MSG_REJECT),
        )

    async def on_group_join_request(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_JOIN_REQUEST, BotEventNormalizer.from_join_request(event)
        )

    async def on_friend_add(self, event):
        await self._dispatch_bot_event(
            EVENT_FRIEND_ADD, BotEventNormalizer.from_c2c_manage(event, EVENT_FRIEND_ADD)
        )

    async def on_friend_del(self, event):
        await self._dispatch_bot_event(
            EVENT_FRIEND_DEL, BotEventNormalizer.from_c2c_manage(event, EVENT_FRIEND_DEL)
        )

    async def on_c2c_msg_receive(self, event):
        await self._dispatch_bot_event(
            EVENT_C2C_MSG_RECEIVE, BotEventNormalizer.from_c2c_manage(event, EVENT_C2C_MSG_RECEIVE)
        )

    async def on_c2c_msg_reject(self, event):
        await self._dispatch_bot_event(
            EVENT_C2C_MSG_REJECT, BotEventNormalizer.from_c2c_manage(event, EVENT_C2C_MSG_REJECT)
        )

    # ---------- 群成员进出（Intents.group_member_event） ----------

    async def on_group_member_add(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_MEMBER_ADD,
            BotEventNormalizer.from_group_member(event, EVENT_GROUP_MEMBER_ADD),
        )

    async def on_group_member_quit(self, event):
        await self._dispatch_bot_event(
            EVENT_GROUP_MEMBER_QUIT,
            BotEventNormalizer.from_group_member(event, EVENT_GROUP_MEMBER_QUIT),
        )

    # ---------- 互动事件（Intents.interaction） ----------

    async def on_interaction_create(self, interaction):
        """消息按钮点击 / 快捷菜单 / 消息反馈 / 授权（type 11~20 全谱）。

        botpy 的 `Connection.parse_interaction_create` 会在收到
        `INTERACTION_CREATE` 时调用本方法（方法名由 `ws_dispatch` 按
        `"on_" + event` 查找，**写错就是静默丢失**）。

        官方：type=11（消息按钮）/ 12（快捷菜单）必须 3 秒内回应，
        否则用户端一直 loading；其他类型无需回应。**兜底回应在
        `Dispatcher.dispatch_event`**（插件忘了回应时补一次）。
        """
        await self._dispatch_bot_event(
            EVENT_INTERACTION_CREATE, BotEventNormalizer.from_interaction(interaction)
        )

    async def _dispatch_bot_event(self, event_type: str, bot_event) -> None:
        """统一出口：记录一行日志后交 Dispatcher。"""
        log.info(
            "收到事件：{} 群={} 用户={}",
            event_type, bot_event.group_openid, bot_event.user_openid,
        )
        await self.dispatcher.dispatch_event(bot_event)
