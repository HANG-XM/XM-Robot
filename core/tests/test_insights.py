"""统计面板洞察：/api/stats/insights（近14天趋势 + 近7天Top + 命令Top）。

- daily_trend 按本地自然日分日、direction 分列
- 近 7 天窗口 = 今天 + 前 6 天：边界日归属正确
- 空库返回结构完整且数值 0
- command_top 与任务二 command_stats 数据源一致（排序透传）
"""

import asyncio
import datetime as dt

import pytest

from qqbot.api.routes_status import get_insights
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models


@pytest.fixture
def db(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    yield
    storage_db._engine = before


def _ts(day: dt.date, hour=12, minute=0, second=0) -> int:
    return int(dt.datetime.combine(day, dt.time(hour, minute, second)).timestamp())


def _insert(**kw) -> None:
    with storage_db.get_session() as session:
        session.add(storage_models.Message(**kw))
        session.commit()


def _insights() -> dict:
    return asyncio.run(get_insights())


# ---------- daily_trend ----------


def test_daily_trend_per_day_per_direction(db):
    today = dt.date.today()
    yesterday = today - dt.timedelta(days=1)
    d2 = today - dt.timedelta(days=2)
    # 今天 2 in 1 out；昨天 1 in；前天 3 out
    for _ in range(2):
        _insert(direction="in", user_openid="U", timestamp=_ts(today))
    _insert(direction="out", user_openid="U", timestamp=_ts(today))
    _insert(direction="in", user_openid="U", timestamp=_ts(yesterday))
    for _ in range(3):
        _insert(direction="out", user_openid="U", timestamp=_ts(d2))

    r = _insights()
    trend = r["daily_trend"]
    assert len(trend) == 14
    assert trend[0]["date"] == (today - dt.timedelta(days=13)).isoformat()
    assert trend[-1] == {"date": today.isoformat(), "in": 2, "out": 1}
    assert trend[-2] == {"date": yesterday.isoformat(), "in": 1, "out": 0}
    assert trend[-3] == {"date": d2.isoformat(), "in": 0, "out": 3}
    # 无数据的日全 0
    mid = trend[5]
    assert mid == {"date": (today - dt.timedelta(days=8)).isoformat(), "in": 0, "out": 0}


# ---------- 近 7 天边界 ----------


def test_top_users_window_boundary(db):
    today = dt.date.today()
    # 窗口首日（今天-6）00:00:01 → 计入
    _insert(direction="in", user_openid="UA", timestamp=_ts(today - dt.timedelta(days=6), 0, 0, 1))
    # 今天 00:00:01 → 计入
    _insert(direction="in", user_openid="UA", timestamp=_ts(today, 0, 0, 1))
    # 7 天前 23:59:59 → 窗口外
    _insert(direction="in", user_openid="UB", timestamp=_ts(today - dt.timedelta(days=7), 23, 59, 59))

    r = _insights()
    users = {u["user_openid"]: u["count"] for u in r["top_users"]}
    assert users.get("UA") == 2, "窗口首日 00:00:01 与今天 00:00:01 都应计入"
    assert "UB" not in users, "7 天前 23:59:59 不属于近 7 天窗口"


def test_top_groups_counts_and_excludes_empty(db):
    today = dt.date.today()
    for _ in range(2):
        _insert(direction="in", group_openid="G1", user_openid="U", timestamp=_ts(today))
    _insert(direction="in", group_openid="G2", user_openid="U", timestamp=_ts(today))
    _insert(direction="in", group_openid=None, user_openid="U", timestamp=_ts(today))
    _insert(direction="in", group_openid="", user_openid="U", timestamp=_ts(today))

    r = _insights()
    assert r["top_groups"] == [
        {"group_openid": "G1", "count": 2},
        {"group_openid": "G2", "count": 1},
    ], "按计数降序，排除 None 与空串"


# ---------- 空库 ----------


def test_empty_db_complete_structure(db):
    r = _insights()
    assert len(r["daily_trend"]) == 14
    assert all(t["in"] == 0 and t["out"] == 0 for t in r["daily_trend"])
    assert r["top_groups"] == []
    assert r["top_users"] == []
    assert r["command_top"] == []


# ---------- command_top ----------


def test_command_top_sorted_passthrough(db):
    with storage_db.get_session() as session:
        session.add(storage_models.CommandStat(plugin="p1", command="c1", count=3))
        session.add(storage_models.CommandStat(plugin="p2", command="c2", count=9))
        session.commit()

    r = _insights()
    assert r["command_top"] == [
        {"plugin": "p2", "command": "c2", "count": 9},
        {"plugin": "p1", "command": "c1", "count": 3},
    ], "与任务二 command_stats 同源，按 count 降序透传"
