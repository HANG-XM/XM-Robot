"""Bot 在线判据的唯一性与真实性。

背景（读 botpy 1.0.2 源码确认）：断连时 botpy 只做「把会话放回重连队列」
（`gateway.py` 的 `on_closed` → `ConnectionSession.add` → `multi_run` 的 `while True`），
**不会结束 `client.start()` 这个任务**。因此 `not task.done()` 在整个运行期恒为 False ——
拿「任务还活着」当「在线」，会把「连接中」和「已掉线」全部报成在线。

在线判据只能有一个来源：`_bot_status`（not_configured / connecting / connected / disconnected）。
"""

import asyncio

import pytest

from qqbot.app import QQBotApp


class _PendingTask:
    """未结束的任务替身 —— 真实的 client.start() 任务正是如此。"""

    def done(self) -> bool:
        return False


class _FakeApi:
    def __init__(self, fail: bool) -> None:
        self.fail = fail

    async def get_gateway(self):
        if self.fail:
            raise RuntimeError("platform unreachable")
        return {"url": "wss://example.invalid"}


class _FakeClient:
    def __init__(self, fail: bool) -> None:
        self.api = _FakeApi(fail)


def make_app(status: str, probe_fail: bool = False) -> QQBotApp:
    """只装配状态相关字段。

    `_bot_online` / `_get_bot_status` / `_probe_bot_alive` 都是纯状态方法，
    用 `object.__new__` 跳过 `__init__`（它需要 5 个协作对象）是刻意的。
    """
    app = object.__new__(QQBotApp)
    app._bot_status = status
    app._bot_name = None
    app.client = _FakeClient(probe_fail)
    app._client_task = _PendingTask()
    return app


# ---------- 1. 判据唯一：在线 ⇔ _bot_status == "connected" ----------


@pytest.mark.parametrize(
    "status, expected",
    [
        ("connected", True),
        ("connecting", False),
        ("disconnected", False),
        ("not_configured", False),
    ],
)
def test_bot_online_follows_status(status, expected):
    assert make_app(status)._bot_online() is expected


def test_bot_online_and_status_agree():
    """/api/stats 的 bot_online 与 /api/status 的 bot 必须是同一状态源的两种写法。"""
    for status in ("connected", "connecting", "disconnected", "not_configured"):
        app = make_app(status)
        assert app._bot_online() is (app._get_bot_status()["bot"] == "connected"), status


# ---------- 2. 断开可感知：保活探测能降级、也能恢复 ----------


def test_probe_failure_marks_disconnected():
    app = make_app("connected", probe_fail=True)
    asyncio.run(app._probe_bot_alive())
    assert app._bot_status == "disconnected"


def test_probe_success_restores_connected():
    app = make_app("disconnected", probe_fail=False)
    asyncio.run(app._probe_bot_alive())
    assert app._bot_status == "connected"


def test_probe_never_upgrades_from_connecting():
    """WS 还没 ready 时平台可达不代表 Bot 在线 —— 探测不许把 connecting 抬成 connected。"""
    app = make_app("connecting", probe_fail=False)
    asyncio.run(app._probe_bot_alive())
    assert app._bot_status == "connecting"


def test_probe_never_downgrades_non_connected():
    """not_configured / connecting 不该被探测改写成 disconnected。"""
    app = make_app("not_configured", probe_fail=True)
    asyncio.run(app._probe_bot_alive())
    assert app._bot_status == "not_configured"
