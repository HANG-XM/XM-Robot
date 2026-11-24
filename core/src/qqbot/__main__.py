"""命令行入口：python -m qqbot 或 qqbot-core。

启动后第一行 stdout 输出 {"port": <int>, "token": "<str>"}，供 Electron 读取。
"""

import asyncio

from qqbot.app import QQBotApp
from qqbot.config import load_settings
from qqbot.framework.active_service import ActiveMessageService
from qqbot.framework.blacklist import Blacklist
from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.group_admin import GroupAdminService
from qqbot.framework.interaction import InteractionService
from qqbot.framework.menu_panel import MenuPanelService
from qqbot.framework.user_info import UserInfoService
from qqbot.framework.recall import MessageRecallService
from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.rich_media import RichMediaService
from qqbot.framework.scheduler import TimerRegistry
from qqbot.framework.sender import MessageSender
from qqbot.logging import get_logger, setup_logging
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db


def main() -> None:
    # 先按默认级别初始化日志：load_settings 在配置损坏时需要记录 ERROR（含文件与错误位置）
    setup_logging()
    settings = load_settings()
    if settings.log_level.upper() != "INFO":
        setup_logging(settings.log_level)  # 按配置重建日志 sink
    log = get_logger("main")
    log.info("QQBot 核心启动中，配置：{}", settings.masked_summary())
    if settings.config_load_failed:
        log.warning("配置文件加载失败，已降级为默认配置；请通过设置页导入合法配置修复")

    # 框架组件初始化（QQ 客户端需在事件循环内创建，见 app.py）
    bus = EventBus()
    reply_manager = ReplyManager()
    sender = MessageSender(api=None, reply_manager=reply_manager, bus=bus)
    active_service = ActiveMessageService(api=None, storage=storage_db)
    rich_media = RichMediaService(api=None)
    group_admin = GroupAdminService(api=None)
    menu_panel = MenuPanelService(api=None)
    user_info = UserInfoService(api=None)
    recall = MessageRecallService(api=None)
    interaction = InteractionService(api=None)
    plugin_manager = PluginManager(plugins_dir=settings.plugins_dir)
    timers = TimerRegistry()
    blacklist = Blacklist(storage_db)
    dispatcher = Dispatcher(
        bus=bus,
        reply_manager=reply_manager,
        plugin_manager=plugin_manager,
        settings=settings,
        blacklist=blacklist,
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
            group_admin=group_admin,
            menu_panel=menu_panel,
            user_info=user_info,
            recall=recall,
            interaction=interaction,
            timers=timers,
            blacklist=blacklist,
        )
        asyncio.run(app.run())
    except KeyboardInterrupt:
        # uvicorn 已优雅退出，这里仅兜底
        pass


if __name__ == "__main__":
    main()
