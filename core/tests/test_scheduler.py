"""TimerRegistry（插件定时任务框架）：单元测试 + 经真实 manager.disable 的集成路径。

覆盖施工单七条要求：
- 0.05s 间隔任务在 0.3s 内至少触发 3 次
- 回调抛异常后任务继续跑（第二次仍触发）
- cancel_plugin 后不再触发
- add_daily 非法时刻报错；合法时刻下次触发计算正确（含跨天）
- 同名重注册：旧任务取消、新任务生效
- 同插件内 name 重复注册报 QQBotFrameworkError 子类
- 真实 manager.disable() 流程验证定时器被摘除（集成，不是只测 registry 单元）
"""

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from qqbot.framework.errors import QQBotFrameworkError
from qqbot.framework.scheduler import TimerRegistry, parse_hhmm, seconds_until
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db


def _make_registry(plugin: str = "p") -> TimerRegistry:
    """模拟 manager 在 on_load 窗口内设好的归属上下文。"""
    reg = TimerRegistry()
    reg.set_current_plugin(plugin)
    return reg


# ---------- 单元：间隔触发 / 异常隔离 / 取消 ----------


def test_interval_fires_at_least_3_times_in_03s():
    async def main() -> int:
        reg = _make_registry()
        hits = 0

        async def cb() -> None:
            nonlocal hits
            hits += 1

        reg.add_timer("t", cb, every=0.05)
        await asyncio.sleep(0.3)
        reg.cancel_plugin("p")
        return hits

    assert asyncio.run(main()) >= 3


def test_callback_exception_does_not_kill_loop():
    async def main() -> int:
        reg = _make_registry()
        hits = 0

        async def cb() -> None:
            nonlocal hits
            hits += 1
            if hits == 1:
                raise RuntimeError("boom")

        reg.add_timer("t", cb, every=0.05)
        await asyncio.sleep(0.25)
        reg.cancel_plugin("p")
        return hits

    assert asyncio.run(main()) >= 2, "回调抛异常后任务应继续触发"


def test_cancel_plugin_stops_firing():
    async def main() -> int:
        reg = _make_registry()
        hits = 0

        async def cb() -> None:
            nonlocal hits
            hits += 1

        reg.add_timer("t", cb, every=0.03)
        await asyncio.sleep(0.1)
        reg.cancel_plugin("p")
        frozen = hits
        await asyncio.sleep(0.15)
        return hits - frozen

    assert asyncio.run(main()) == 0


# ---------- 单元：每日定时 ----------


def test_daily_invalid_at_raises():
    reg = _make_registry()

    async def cb() -> None:
        pass

    for bad in ("25:99", "24:00", "12:60", "12:5", "ab:cd", ""):
        with pytest.raises(QQBotFrameworkError):
            reg.add_daily("x", cb, at=bad)


def test_parse_hhmm():
    assert parse_hhmm("08:30") == (8, 30)
    assert parse_hhmm("9:05") == (9, 5)
    with pytest.raises(QQBotFrameworkError):
        parse_hhmm("25:99")


def test_daily_next_run_including_cross_day():
    now = datetime(2026, 1, 1, 10, 0, 0)
    # 当天未来时刻
    assert seconds_until(10, 30, now) == pytest.approx(30 * 60)
    # 跨天：今天的 09:00 已过 → 明天 09:00（23 小时后）
    assert seconds_until(9, 0, now) == pytest.approx(23 * 3600)
    # 恰好等于当前时刻 → 顺延到明天（避免 0 间隔连发）
    assert seconds_until(10, 0, now) == pytest.approx(24 * 3600)


def test_daily_loop_fires(monkeypatch):
    """每日任务的循环体（seconds_until → 触发）真实跑通。"""

    async def main() -> int:
        reg = _make_registry()
        hits = 0

        async def cb() -> None:
            nonlocal hits
            hits += 1

        reg.add_daily("d", cb, at="00:00")
        await asyncio.sleep(0.2)
        reg.cancel_plugin("p")
        return hits

    monkeypatch.setattr("qqbot.framework.scheduler.seconds_until", lambda *a, **k: 0.05)
    assert asyncio.run(main()) >= 2


# ---------- 单元：重名与重注册 ----------


def test_duplicate_name_raises():
    async def main() -> None:
        reg = _make_registry()

        async def cb() -> None:
            pass

        reg.add_timer("t", cb, every=60)
        with pytest.raises(QQBotFrameworkError):
            reg.add_timer("t", cb, every=60)

    asyncio.run(main())


def test_reregister_same_name_replaces_old():
    async def main() -> tuple[int, int, int]:
        reg = _make_registry()
        hits1 = 0
        hits2 = 0

        async def cb1() -> None:
            nonlocal hits1
            hits1 += 1

        async def cb2() -> None:
            nonlocal hits2
            hits2 += 1

        reg.add_timer("t", cb1, every=0.03)
        await asyncio.sleep(0.1)
        # 重新进入 on_load 窗口（模拟热重载后 on_load 重跑）
        reg.set_current_plugin("p")
        reg.add_timer("t", cb2, every=0.03)  # 跨窗口同名重注册：旧任务应被取消
        frozen1 = hits1
        await asyncio.sleep(0.12)
        reg.cancel_plugin("p")
        return frozen1, hits1, hits2

    frozen1, after1, hits2 = asyncio.run(main())
    assert after1 == frozen1, "旧任务没被取消，重注册后还在跑"
    assert hits2 >= 2, "新任务没生效"


# ---------- 集成：真实 manager.disable() 流程 ----------

PLUGIN_MAIN = '''
from qqbot.plugin import Plugin


class P(Plugin):
    async def on_load(self, framework) -> None:
        self.hits = 0

        async def tick() -> None:
            self.hits += 1

        framework.timers.add_timer("tick", tick, 0.03)
'''


@pytest.fixture
def env(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    framework = SimpleNamespace(bus=None, timers=TimerRegistry())
    yield SimpleNamespace(dir=plugins_dir, framework=framework, tmp=tmp_path)
    storage_db._engine = before


def _write_plugin(root, name: str) -> None:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.toml").write_text(
        f'[plugin]\nname = "{name}"\nversion = "1.0"\n', encoding="utf-8"
    )
    (d / "main.py").write_text(PLUGIN_MAIN, encoding="utf-8")


def test_disable_removes_timers_via_manager(env):
    """真实 manager.disable() 流程：框架在 on_unload 之前兜底摘除定时器。"""
    _write_plugin(env.dir, "alpha")

    async def drive() -> tuple[int, int]:
        m = PluginManager(str(env.dir), framework=env.framework)
        await m.load_all()
        p = m.plugins["alpha"]
        await asyncio.sleep(0.15)
        before = p.hits
        assert before >= 2, "定时器在加载后没有触发"
        await m.disable("alpha")
        await asyncio.sleep(0.15)
        return before, p.hits

    before, after = asyncio.run(drive())
    assert after == before, f"禁用后定时器仍在触发（{before} -> {after}）"


def test_enable_re_registers_timers(env):
    """禁用再启用：on_load 重跑、定时器重新注册并恢复触发。"""
    _write_plugin(env.dir, "alpha")

    async def drive() -> int:
        m = PluginManager(str(env.dir), framework=env.framework)
        await m.load_all()
        await m.disable("alpha")
        p = m.plugins["alpha"]
        frozen = p.hits
        await asyncio.sleep(0.1)
        assert p.hits == frozen, "禁用后定时器不应触发"
        await m.enable("alpha")
        await asyncio.sleep(0.12)
        return p.hits - frozen

    assert asyncio.run(drive()) >= 1, "启用后定时器应恢复触发"
