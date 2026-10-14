"""状态查询路由：/api/status（存活）+ /api/stats（仪表盘聚合数据）。"""

import time
from collections import deque

from fastapi import APIRouter, Depends, Request

from qqbot.api import auth

router = APIRouter(dependencies=[Depends(auth.verify_token)])

# 消息量统计窗口：保留最近 60 个分钟桶
_WINDOW_MINUTES = 60


class StatsRecorder:
    """消息量统计器：订阅 bus 的 message.received，按分钟分桶计数。"""

    def __init__(self) -> None:
        self.total_messages = 0
        # 每桶 (分钟起点时间戳, 该分钟消息数)
        self._buckets: deque[tuple[int, int]] = deque()

    def record_message(self) -> None:
        self.total_messages += 1
        minute = int(time.time()) // 60 * 60
        if self._buckets and self._buckets[-1][0] == minute:
            self._buckets[-1] = (minute, self._buckets[-1][1] + 1)
        else:
            self._buckets.append((minute, 1))
        cutoff = minute - _WINDOW_MINUTES * 60
        while self._buckets and self._buckets[0][0] < cutoff:
            self._buckets.popleft()

    def per_minute(self) -> list[dict]:
        return [{"minute": m, "count": c} for m, c in self._buckets]


@router.get("/api/status")
async def get_status(request: Request) -> dict:
    """返回服务运行状态与运行时长（秒）。"""
    started_at: float = request.app.state.started_at
    return {"status": "ok", "uptime": round(time.time() - started_at, 2)}


@router.get("/api/stats")
async def get_stats(request: Request) -> dict:
    """仪表盘聚合：Bot 在线状态、消息量、今日主动消息量、插件数。"""
    app = request.app
    started_at: float = app.state.started_at
    stats: StatsRecorder | None = getattr(app.state, "stats", None)
    status_provider = getattr(app.state, "status_provider", None)
    active_service = getattr(app.state, "active_service", None)
    plugin_manager = getattr(app.state, "plugin_manager", None)

    bot_online = bool(status_provider()) if callable(status_provider) else False

    today_active = 0
    quota_limit = 0
    if active_service is not None:
        quota = active_service.get_quota()
        today_active = sum(item["count"] for item in quota["items"])
        quota_limit = quota["limit"]

    plugin_count = len(plugin_manager.plugins) if plugin_manager is not None else 0

    per_minute = stats.per_minute() if stats else []
    last_minute = per_minute[-1]["count"] if per_minute else 0

    return {
        "uptime": round(time.time() - started_at, 2),
        "bot_online": bot_online,
        "total_messages": stats.total_messages if stats else 0,
        "messages_per_minute": per_minute,
        "last_minute_messages": last_minute,
        "today_active_messages": today_active,
        "active_quota_limit": quota_limit,
        "plugin_count": plugin_count,
    }
