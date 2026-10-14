"""QQ 客户端：botpy.Client 子类，接收平台事件并转交 Dispatcher。"""

import botpy
from botpy.http import Route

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
        log.info("收到单聊消息：msg_id={} 内容={}", message.id, (message.content or "")[:50])
        await self.dispatcher.dispatch(EventNormalizer.from_c2c(message))

    async def on_group_at_message_create(self, message):
        log.info(
            "收到群聊@消息：群={} msg_id={} 内容={}",
            message.group_openid, message.id, (message.content or "")[:50],
        )
        await self.dispatcher.dispatch(EventNormalizer.from_group_at(message))

    async def on_group_message_create(self, message):
        log.info(
            "收到群聊消息（全量）：群={} msg_id={} 内容={}",
            message.group_openid, message.id, (message.content or "")[:50],
        )
        await self.dispatcher.dispatch(EventNormalizer.from_group(message))
