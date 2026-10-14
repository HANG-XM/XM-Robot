"""命令行入口：python -m qqbot 或 qqbot-core。

启动后第一行 stdout 输出 {"port": <int>, "token": "<str>"}，供 Electron 读取。
"""

import asyncio

from qqbot.app import QQBotApp
from qqbot.config import load_settings
from qqbot.framework.active_service import ActiveMessageService
from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.rich_media import RichMediaService
from qqbot.framework.sender import MessageSender
from qqbot.logging import get_logger, setup_logging
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    log = get_logger("main")
    log.info("QQBot 核心启动中，配置：{}", settings.masked_summary())

    # 框架组件初始化（QQ 客户端需在事件循环内创建，见 app.py）
    bus = EventBus()
    reply_manager = ReplyManager()
    sender = MessageSender(api=None, reply_manager=reply_manager)
    active_service = ActiveMessageService(api=None, storage=storage_db)
    rich_media = RichMediaService(api=None)
    plugin_manager = PluginManager(plugins_dir=settings.plugins_dir, watch_plugins=settings.watch_plugins)
    dispatcher = Dispatcher(
        bus=bus,
        reply_manager=reply_manager,
        plugin_manager=plugin_manager,
        settings=settings,
    )

    try:
        app = QQBotApp(
            settings,
            bus=bus,
            reply_manager=reply_manager,
            dispatcher=dispatcher,
            sender=sender,
            plugin_manager=plugin_manager,
            active_service=active_service,
            rich_media=rich_media,
        )
        asyncio.run(app.run())
    except KeyboardInterrupt:
        # uvicorn 已优雅退出，这里仅兜底
        pass


if __name__ == "__main__":
    main()
