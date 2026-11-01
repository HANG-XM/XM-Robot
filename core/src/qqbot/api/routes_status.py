"""状态查询路由：/api/status（存活）+ /api/stats（仪表盘聚合数据）。"""

import datetime as dt
import time
from collections import deque

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlmodel import select

from qqbot.api import auth
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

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
    """返回服务运行状态、运行时长与 Bot 连接状态。"""
    started_at: float = request.app.state.started_at
    bot_status_provider = getattr(request.app.state, "bot_status_provider", None)
    bot_info = bot_status_provider() if callable(bot_status_provider) else {"bot": "not_configured", "bot_name": None}
    return {
        "status": "ok",
        "uptime": round(time.time() - started_at, 2),
        "bot": bot_info["bot"],
        "bot_name": bot_info["bot_name"],
        "config_load_failed": bool(getattr(request.app.state, "config_load_failed", False)),
    }


class TestConnectionBody(BaseModel):
    appid: str
    secret: str
    intents: bool = True


@router.post("/api/test-connection")
async def test_connection(body: TestConnectionBody) -> dict:
    """用临时凭据测试与 QQ 平台的连通性，不修改现有配置。"""
    import asyncio

    import aiohttp

    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            # 1. 获取 access_token
            async with session.post(
                "https://api.bot.qq.com/app/getAppAccessToken",
                json={"appId": body.appid, "clientSecret": body.secret},
            ) as resp:
                token_data = await resp.json()
                if resp.status != 200 or "access_token" not in token_data:
                    return {"ok": False, "error": token_data.get("message", "获取 access_token 失败")}

            access_token = token_data["access_token"]
            headers = {"Authorization": f"QQBot {access_token}"}

            # 2. 获取机器人信息
            async with session.get("https://api.bot.qq.com/users/@me", headers=headers) as resp:
                me_data = await resp.json()
                if resp.status != 200:
                    return {"ok": False, "error": me_data.get("message", "获取机器人信息失败")}
                return {"ok": True, "bot_name": me_data.get("username") or me_data.get("id", "")}
    except asyncio.TimeoutError:
        return {"ok": False, "error": "连接超时（10 秒）"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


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
        "config_load_failed": bool(getattr(app.state, "config_load_failed", False)),
    }


@router.get("/api/stats/commands")
async def get_command_stats(limit: int = 50) -> list[dict]:
    """命令使用统计（command_stats 表，dispatcher 单点计数的落库结果），按 count 降序。"""
    limit = max(1, limit)
    with storage_db.get_session() as session:
        rows = session.exec(
            select(storage_models.CommandStat)
            .order_by(
                storage_models.CommandStat.count.desc(),
                storage_models.CommandStat.last_used_at.desc(),  # 次序键：同 count 稳定排序
            )
            .limit(limit)
        ).all()
    return [
        {"plugin": r.plugin, "command": r.command, "count": r.count, "last_used_at": r.last_used_at}
        for r in rows
    ]


def _local_midnight(day: dt.date) -> int:
    """本地时区某日 00:00:00 的 epoch 秒。"""
    return int(dt.datetime.combine(day, dt.time.min).timestamp())


@router.get("/api/stats/insights")
async def get_insights() -> dict:
    """落库数据洞察：近 14 天趋势 + 近 7 天群/用户 Top10 + 命令 Top10。

    日界按本地时区自然日；「近 7 天」= 今天 + 前 6 天（共 7 个自然日）。
    空库 / 空区间返回空数组与全 0，不报错。
    """
    today = dt.date.today()
    trend_start = _local_midnight(today - dt.timedelta(days=13))
    week_start = _local_midnight(today - dt.timedelta(days=6))

    # daily_trend：一次 SQL 按本地日 + direction 聚合（依赖 idx_messages_ts）
    trend: dict[str, dict[str, int]] = {
        (today - dt.timedelta(days=i)).isoformat(): {"date": (today - dt.timedelta(days=i)).isoformat(), "in": 0, "out": 0}
        for i in range(13, -1, -1)
    }
    day_expr = func.date(storage_models.Message.timestamp, "unixepoch", "localtime")
    with storage_db.get_session() as session:
        rows = session.exec(
            select(day_expr.label("day"), storage_models.Message.direction, func.count())
            .where(
                storage_models.Message.timestamp >= trend_start,
                storage_models.Message.direction.in_(("in", "out")),
            )
            .group_by(day_expr, storage_models.Message.direction)
        ).all()
        for day, direction, count in rows:
            if day in trend:
                trend[day][direction] = count

        # top_groups：近 7 天按群计数。Group 表无名称字段（仅 openid/created_at/updated_at），
        # 以 group_openid 作为展示名。
        group_rows = session.exec(
            select(storage_models.Message.group_openid, func.count())
            .where(
                storage_models.Message.timestamp >= week_start,
                storage_models.Message.group_openid.is_not(None),
                storage_models.Message.group_openid != "",
            )
            .group_by(storage_models.Message.group_openid)
            .order_by(func.count().desc(), storage_models.Message.group_openid)
            .limit(10)
        ).all()

        # top_users：近 7 天按用户计数
        user_rows = session.exec(
            select(storage_models.Message.user_openid, func.count())
            .where(
                storage_models.Message.timestamp >= week_start,
                storage_models.Message.user_openid.is_not(None),
                storage_models.Message.user_openid != "",
            )
            .group_by(storage_models.Message.user_openid)
            .order_by(func.count().desc(), storage_models.Message.user_openid)
            .limit(10)
        ).all()

        # command_top：直接读 command_stats（任务二数据源），排序口径一致
        cmd_rows = session.exec(
            select(storage_models.CommandStat)
            .order_by(
                storage_models.CommandStat.count.desc(),
                storage_models.CommandStat.last_used_at.desc(),
            )
            .limit(10)
        ).all()

    return {
        "daily_trend": [trend[(today - dt.timedelta(days=i)).isoformat()] for i in range(13, -1, -1)],
        "top_groups": [{"group_openid": g, "count": c} for g, c in group_rows],
        "top_users": [{"user_openid": u, "count": c} for u, c in user_rows],
        "command_top": [
            {"plugin": r.plugin, "command": r.command, "count": r.count} for r in cmd_rows
        ],
    }
