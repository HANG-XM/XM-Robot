"""核心应用编排：装配配置、日志、存储、API 服务与 QQ 客户端。"""

import asyncio
import json
from contextlib import suppress
from typing import Any

import uvicorn
from botpy.flags import Intents

from qqbot.api.auth import generate_token
from qqbot.api.server import create_app
from qqbot.config import Settings
from qqbot.framework.active_service import ActiveMessageService
from qqbot.framework.bus import EventBus
from qqbot.framework.client import QQBotClient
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
from qqbot.logging import get_logger
from qqbot.plugin.manager import PluginManager
from qqbot.storage.db import init_db

log = get_logger("app")

# Bot 保活探测间隔（秒）。botpy 断连后只在内部重连、不结束 client.start() 任务，
# 所以「任务还活着」不能当「在线」—— 必须主动探测平台可达性。
_BOT_KEEPALIVE_INTERVAL = 30


def build_intents(enabled: bool) -> Intents:
    """构造 botpy 事件订阅位（抽成函数是为了可被测试直接验证）。

    三个订阅位都是公域群场景可用的：
    - `public_messages`（1<<25）：群聊 / C2C 消息 + 群与好友管理事件
    - `group_member_event`（1<<24）：群成员进出
    - `interaction`（1<<26）：按钮互动 —— 官方 FAQ 明确「消息按钮已开放到所有机器人
      均可使用，无需单独申请」。

    enabled=False 时不订阅任何事件（用户在设置里关掉）。
    **注意**：订阅 `interaction` 会收到 type 11~20 的全谱，框架全部透传给插件，
    由插件按 `ctx.event.interaction_type` 过滤。
    """
    if not enabled:
        return Intents.none()
    return Intents(public_messages=True, group_member_event=True, interaction=True)


class QQBotApp:
    """QQBot 核心应用：Web 服务与 QQ 客户端并行运行。"""

    def __init__(
        self,
        settings: Settings,
        bus: EventBus,
        reply_manager: ReplyManager,
        dispatcher: Dispatcher,
        sender: MessageSender,
        plugin_manager: PluginManager | None = None,
        active_service: ActiveMessageService | None = None,
        rich_media: RichMediaService | None = None,
        group_admin: GroupAdminService | None = None,
        menu_panel: MenuPanelService | None = None,
        user_info: UserInfoService | None = None,
        recall: MessageRecallService | None = None,
        interaction: InteractionService | None = None,
        timers: TimerRegistry | None = None,
        blacklist: Any = None,
    ) -> None:
        self.settings = settings
        self.bus = bus
        self.reply_manager = reply_manager
        self.dispatcher = dispatcher
        self.sender = sender
        self.plugin_manager = plugin_manager
        self.active_service = active_service
        self.rich_media = rich_media
        self.group_admin = group_admin
        self.menu_panel = menu_panel
        self.user_info = user_info
        self.recall = recall
        self.interaction = interaction
        self.blacklist = blacklist
        # 插件定时任务注册表：插件经 framework.timers 注册，manager 禁用/卸载时兜底摘除
        self.timers = timers
        # 反注框架门面：dispatcher 构造 PluginContext 时使用，插件经 ctx.framework 触达能力
        self.dispatcher.framework = self
        if self.plugin_manager is not None:
            self.plugin_manager.framework = self
        self.client: QQBotClient | None = None
        self._client_task: asyncio.Task | None = None
        self._keepalive_task: asyncio.Task | None = None
        self.token: str = ""
        self._server: uvicorn.Server | None = None
        # Bot 连接状态：not_configured / connecting / connected / disconnected
        self._bot_status = "not_configured"
        self._bot_name: str | None = None

    async def run(self) -> None:
        """启动核心并阻塞运行，直到收到退出信号（Ctrl+C 等）。"""
        # 1. Web 服务
        self.token = generate_token()
        fastapi_app = create_app(
            self.token,
            bus=self.bus,
            plugin_manager=self.plugin_manager,
            active_service=self.active_service,
            dispatcher=self.dispatcher,
            status_provider=self._bot_online,
            bot_status_provider=self._get_bot_status,
            config_load_failed=self.settings.config_load_failed,
            blacklist=self.blacklist,
            rich_media=self.rich_media,
            settings=self.settings,
        )
        init_db(self.settings.db_path)
        self.reply_manager.start()

        # 日志桥接到总线（/ws/logs 推送源）
        from qqbot.logging import attach_bus
        attach_bus(self.bus, asyncio.get_running_loop())
        # 主动消息关键事件通知（额度耗尽/权限拒绝）
        if self.active_service is not None:
            self.active_service.set_bus(self.bus)

        # 订阅 Bot 状态变更，维护 _bot_status / _bot_name
        async def _on_status_changed(payload: dict) -> None:
            if payload.get("status") == "ready":
                self._bot_status = "connected"
                self._bot_name = payload.get("bot_name")

        self.bus.subscribe("status.changed", _on_status_changed)

        # 插件系统：加载全部插件（数据库就绪后，插件可用 KV）
        if self.plugin_manager is not None:
            await self.plugin_manager.load_all()

        config = uvicorn.Config(
            fastapi_app,
            host="127.0.0.1",
            port=0,  # 由系统分配可用端口
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        server_task = asyncio.create_task(self._server.serve(), name="uvicorn")

        port = await self._wait_for_port(server_task)
        # 第一行 stdout 输出握手信息，供 Electron 主进程读取
        print(json.dumps({"port": port, "token": self.token}), flush=True)
        log.info("API 服务已就绪：127.0.0.1:{}", port)

        # 2. QQ 客户端（与 Web 服务并行）
        if self.settings.appid and self.settings.secret.get_secret_value():
            await self._start_qq_client()
        else:
            self._bot_status = "not_configured"
            log.info("核心已启动（未配置），等待用户填写 appid/secret")

        # 3. 阻塞运行直至退出信号（uvicorn 内部处理 SIGINT/SIGTERM）
        await server_task
        await self._shutdown()
        log.info("核心已退出")

    async def _start_qq_client(self) -> None:
        """创建并启动 QQ 客户端任务，注入 BotAPI 到发送器。"""
        appid = self.settings.appid
        secret = self.settings.secret.get_secret_value()

        intents = build_intents(self.settings.intents)

        # 必须在事件循环内构造：botpy 会绑定当前运行中的事件循环
        self.client = QQBotClient(
            dispatcher=self.dispatcher,
            intents=intents,
            bot_log=None,  # 禁用 botpy 文件日志拓展，保留控制台输出
            ext_handlers=False,
        )
        # botpy 的 BotAPI 在 Client 构造时即创建，直接注入发送器与主动消息/富媒体服务
        self.sender.set_api(self.client.api)
        if self.active_service is not None:
            self.active_service.set_api(self.client.api)
        if self.rich_media is not None:
            self.rich_media.set_api(self.client.api)
        if self.group_admin is not None:
            self.group_admin.set_api(self.client.api)
        if self.menu_panel is not None:
            self.menu_panel.set_api(self.client.api)
        if self.user_info is not None:
            self.user_info.set_api(self.client.api)
        if self.recall is not None:
            self.recall.set_api(self.client.api)
        if self.interaction is not None:
            self.interaction.set_api(self.client.api)

        self._bot_status = "connecting"
        self._client_task = asyncio.create_task(
            self.client.start(appid, secret), name="qq-client"
        )
        self._client_task.add_done_callback(self._on_client_done)
        self._keepalive_task = asyncio.create_task(self._bot_keepalive(), name="bot-keepalive")
        log.info("QQ 客户端启动中（appid={}）", appid)

    def _bot_online(self) -> bool:
        """Bot 在线状态（供 /api/stats）。

        唯一判据是 `_bot_status`：`not self._client_task.done()` 曾经被用在这里，但
        botpy 断连时只把会话放回重连队列、不结束任务，那个表达式恒为 False，
        于是「连接中」「已掉线」都会被报成在线。
        """
        return self._bot_status == "connected"

    async def _probe_bot_alive(self) -> None:
        """单次保活探测：只改 `_bot_status`，不发事件。

        探测用 `GET /gateway`（轻量、不占用 session_start_limit）。方向是刻意单向的：
        - 只在 `connected` 时降级 —— 探测失败代表平台不可达，确实已断线；
        - 只在 `disconnected` 时升级 —— `connecting` 期间平台可达不等于 WS 已 ready。

        WS 秒级重连不会改变状态（避免界面抖动）；长时间断网、凭据失效才会被捕获。
        """
        if self.client is None:
            return
        try:
            await self.client.api.get_gateway()
        except Exception as e:
            if self._bot_status == "connected":
                log.warning("保活探测失败，Bot 判定为断线：{!r}", e)
                self._bot_status = "disconnected"
        else:
            if self._bot_status == "disconnected":
                log.info("保活探测成功，Bot 恢复在线")
                self._bot_status = "connected"

    async def _bot_keepalive(self) -> None:
        """保活循环：随 QQ 客户端任务结束而退出（任务结束时无需外部取消）。"""
        while self._client_task is not None and not self._client_task.done():
            await asyncio.sleep(_BOT_KEEPALIVE_INTERVAL)
            try:
                await self._probe_bot_alive()
            except asyncio.CancelledError:
                raise
            except Exception:
                # 探测自身异常绝不能拖垮这个任务
                log.exception("保活探测异常")

    def _get_bot_status(self) -> dict:
        """返回 Bot 连接状态与名称（供 /api/status）。"""
        return {
            "bot": self._bot_status,
            "bot_name": self._bot_name,
        }

    def _on_client_done(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            self._bot_status = "disconnected"
            log.error("QQ 客户端异常退出：{!r}（请检查 appid/secret 与网络）", exc)
        else:
            self._bot_status = "disconnected"
            log.info("QQ 客户端已停止")

    async def _shutdown(self) -> None:
        """优雅关闭：QQ 客户端 → 插件系统 → 回复清理任务。"""
        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._keepalive_task
        if self._client_task is not None:
            self._client_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._client_task
        if self.client is not None:
            with suppress(Exception):
                await self.client.close()
        if self.plugin_manager is not None:
            await self.plugin_manager.unload_all()
        await self.reply_manager.stop()

    async def _wait_for_port(self, server_task: asyncio.Task) -> int:
        """等待 uvicorn 完成端口绑定，返回实际监听端口。"""
        assert self._server is not None
        while not self._server.started:
            if server_task.done():
                # 启动阶段即失败，抛出真实异常
                server_task.result()
                raise RuntimeError("API 服务启动失败")
            await asyncio.sleep(0.05)
        return self._server.servers[0].sockets[0].getsockname()[1]
