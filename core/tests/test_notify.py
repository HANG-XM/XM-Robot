"""B8 回归：notify 载荷必须携带 level，且分级映射集中在 notify.level_for。

这条测试守的是**跨进程载荷契约** —— 载荷少一个字段，electron 侧不会报错、
不会崩溃，只会静默走 default 分支。所以断言键集合而不是断言某个取值。
"""

import asyncio

import pytest

from qqbot.framework import notify

# 与 electron/main.js:393 的分级语义对齐
VALID_LEVELS = {"critical", "warn", "info"}

# 当前 core 里所有会发布 notify 的 kind（新增 kind 时同步这里）
KNOWN_KINDS = ["quota_exhausted", "active_forbidden", "plugin_error", "plugin_reload_failed"]

EXPECTED_KEYS = {"level", "kind", "title", "detail"}


class FakeBus:
    def __init__(self):
        self.frames = []

    async def publish(self, topic, payload):
        self.frames.append((topic, payload))


@pytest.mark.parametrize("kind", KNOWN_KINDS)
def test_known_kind_has_valid_level(kind):
    assert notify.level_for(kind) in VALID_LEVELS


@pytest.mark.parametrize("kind", KNOWN_KINDS)
def test_payload_contract(kind):
    bus = FakeBus()
    asyncio.run(notify.publish_notify(bus, kind, "标题", "细节"))
    topic, payload = bus.frames[0]
    assert topic == "notify"
    assert set(payload) == EXPECTED_KEYS, "载荷键集合必须与 electron 侧契约一致"
    assert payload["level"] == notify.level_for(kind)
    assert payload["kind"] == kind


def test_unknown_kind_falls_back_without_raising():
    assert notify.level_for("something_new") == notify.DEFAULT_LEVEL


def test_none_bus_is_silent():
    asyncio.run(notify.publish_notify(None, "plugin_error", "t", "d"))  # 不得抛异常


def test_publish_failure_is_swallowed():
    class BoomBus:
        async def publish(self, topic, payload):
            raise RuntimeError("bus down")

    asyncio.run(notify.publish_notify(BoomBus(), "plugin_error", "t", "d"))  # 通知失败不得冒泡


def test_quota_exhausted_is_critical():
    """额度耗尽要让用户看见（会弹系统通知），掉成 warn 就等于又静默了。"""
    assert notify.level_for("quota_exhausted") == "critical"
