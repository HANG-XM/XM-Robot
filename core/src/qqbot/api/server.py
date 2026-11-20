"""FastAPI 应用工厂：HTTP 路由 + WebSocket 事件推送。

鉴权分层：
- HTTP：ASGI 中间件对所有 http 请求强制校验 Bearer Token（WebSocket 握手不受影响）
- WebSocket：/ws/events 通过 query 参数 ?token=xxx 校验
"""

import asyncio
import time
from collections.abc import Callable

from fastapi import FastAPI, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from qqbot import __version__
from qqbot.api import (
    auth,
    routes_about,
    routes_audit,
    routes_blacklist,
    routes_config,
    routes_messages,
    routes_plugins,
    routes_status,
    routes_storage,
)
from qqbot.framework.bus import EventBus
from qqbot.framework.normalizer import MessageEvent
from qqbot.logging import get_logger, log_snapshot

log = get_logger("api")

# WebSocket 推送订阅的主题
WS_TOPICS = ("message.received", "message.blocked", "message.sent", "status.changed", "notify")

# 无效 token 的自定义关闭码
_WS_UNAUTHORIZED_CODE = 4401


class BearerTokenMiddleware:
    """HTTP 请求 Bearer Token 强制校验（ASGI 层，覆盖所有 HTTP 路由）。

    仅作用于 http 作用域且非 OPTIONS（CORS 预检）的请求；
    WebSocket 握手（scope type=websocket）由 /ws/events 自行校验。
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") != "OPTIONS":
            authorization = Headers(scope=scope).get("Authorization")
            if not auth.check_bearer_header(authorization):
                response = JSONResponse(
                    {"detail": "无效的鉴权凭证"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


class OriginLogMiddleware:
    """记录 HTTP 请求的实际 Origin header（最外层，便于排查 CORS 问题）。"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            origin = Headers(scope=scope).get("Origin")
            if origin is not None:
                log.info("HTTP {} {} Origin: {}", scope.get("method"), scope.get("path"), origin)
        await self.app(scope, receive, send)


def create_app(
    token: str,
    bus: EventBus | None = None,
    plugin_manager=None,
    active_service=None,
    dispatcher=None,
    status_provider=None,
    bot_status_provider=None,
    config_load_failed: bool = False,
    blacklist=None,
    rich_media=None,
    settings=None,
) -> FastAPI:
    """创建 FastAPI 应用：全量 Bearer Token 鉴权 + 本地 CORS + WebSocket 推送。

    仅监听 127.0.0.1（由启动方决定）。
    config_load_failed：config.toml 解析失败时为 True，供 /api/status、/api/stats 暴露。
    """
    auth.set_token(token)

    app = FastAPI(
        title="QQBot Core API",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    # 鉴权中间件先注册（内层），CORS 后注册（外层）：预检 OPTIONS 由 CORS 直接响应
    app.add_middleware(BearerTokenMiddleware)
    # 允许 Electron 渲染层（file:// / null）与本地开发调试（http://localhost:* / http://127.0.0.1:*）
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["file://", "null"],
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Origin 日志中间件（最外层）：排查 CORS 时先看实际 Origin
    app.add_middleware(OriginLogMiddleware)

    app.state.started_at = time.time()
    app.state.settings = settings
    app.state.bus = bus
    app.state.plugin_manager = plugin_manager
    app.state.active_service = active_service
    app.state.dispatcher = dispatcher
    app.state.status_provider = status_provider
    app.state.bot_status_provider = bot_status_provider
    app.state.config_load_failed = config_load_failed
    app.state.blacklist = blacklist
    # 主动消息发图/文件：路由要先上传换 file_info 再发包，所以这里也得有实例
    app.state.rich_media = rich_media

    # 消息量统计（仪表盘数据源）
    stats = routes_status.StatsRecorder()
    app.state.stats = stats
    if bus is not None:
        async def _on_message(_event) -> None:
            stats.record_message()

        bus.subscribe("message.received", _on_message)

    app.include_router(routes_status.router)
    app.include_router(routes_config.router)
    app.include_router(routes_plugins.router)
    app.include_router(routes_blacklist.router)
    app.include_router(routes_about.router)
    app.include_router(routes_storage.router)
    app.include_router(routes_messages.router)
    app.include_router(routes_audit.router)

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket, token: str = Query(default="")) -> None:
        """事件推送通道：消息/状态/通知。"""
        await _ws_push_handler(websocket, token, WS_TOPICS)

    @app.websocket("/ws/logs")
    async def ws_logs(websocket: WebSocket, token: str = Query(default="")) -> None:
        """日志推送通道：连接建立时先回填缓冲，再推增量。"""
        await _ws_push_handler(websocket, token, ("log.record",), backlog=log_snapshot)

    @app.websocket("/ws/status")
    async def ws_status(websocket: WebSocket, token: str = Query(default="")) -> None:
        """状态变更推送通道。"""
        await _ws_push_handler(websocket, token, ("status.changed",))

    return app


async def _ws_push_handler(
    websocket: WebSocket,
    token: str,
    topics: tuple[str, ...],
    backlog: Callable[[], list[dict]] | None = None,
) -> None:
    await _ws_events_handler(websocket, token, topics, backlog=backlog)


async def _ws_events_handler(
    websocket: WebSocket,
    token: str,
    topics: tuple[str, ...] = WS_TOPICS,
    backlog: Callable[[], list[dict]] | None = None,
) -> None:
    # 鉴权：query 参数 ?token=xxx，失败拒绝握手
    if not auth.check_token(token):
        await websocket.close(code=_WS_UNAUTHORIZED_CODE, reason="无效的鉴权凭证")
        return

    bus: EventBus | None = websocket.app.state.bus
    await websocket.accept()
    if bus is None:
        await websocket.send_json({"type": "error", "data": {"detail": "事件总线未初始化"}})
        await websocket.close(code=1011)
        return

    # 事件经队列转发，避免慢消费者阻塞总线；容量需容纳日志回填（缓冲上限 500）
    queue: asyncio.Queue = asyncio.Queue(maxsize=1024)

    def _make_handler(topic: str):
        async def handler(event) -> None:
            payload = event.to_payload() if isinstance(event, MessageEvent) else event
            try:
                queue.put_nowait((topic, payload))
            except asyncio.QueueFull:
                log.warning("WebSocket 推送队列已满，丢弃事件：topic={}", topic)

        return handler

    unsubs = [bus.subscribe(topic, _make_handler(topic)) for topic in topics]
    log.info("WebSocket 客户端已连接，订阅主题：{}", ", ".join(topics))

    # 回填历史：订阅已完成，且此处无 await，
    # 因此缓冲快照一定会先于任何实时事件入队（实时事件要等下一个事件循环 tick）
    if backlog is not None:
        for record in backlog():
            try:
                queue.put_nowait((topics[0], record))
            except asyncio.QueueFull:
                log.warning("日志回填超出队列容量，丢弃剩余历史")
                break

    # 同时监听"客户端断开"与"事件到达"，断开即清理订阅
    recv_task = asyncio.create_task(websocket.receive_text())
    get_task = asyncio.create_task(queue.get())
    try:
        while True:
            done, _ = await asyncio.wait({recv_task, get_task}, return_when=asyncio.FIRST_COMPLETED)
            if recv_task in done:
                # 客户端上行仅用于探活；对端断开时在此抛出 WebSocketDisconnect
                recv_task.result()
                recv_task = asyncio.create_task(websocket.receive_text())
            if get_task in done:
                topic, payload = get_task.result()
                await websocket.send_json({"type": topic, "data": payload})
                get_task = asyncio.create_task(queue.get())
    except (WebSocketDisconnect, RuntimeError, ConnectionError):
        pass
    finally:
        recv_task.cancel()
        get_task.cancel()
        for unsub in unsubs:
            unsub()
        log.info("WebSocket 客户端已断开，订阅已清理")
