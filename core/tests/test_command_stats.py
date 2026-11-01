"""命令使用统计：dispatcher 单一计数点 + /api/stats/commands。

- 计数点唯一且在权限检查之后、调用 handler 之前（权限不足 / 插件禁用不计数）
- 连击累加（count+1 upsert），last_used_at 递增
- API 按 count 降序、limit 生效
- 写库炸不影响命令执行（与 sender._record_sent 同口径）
"""

import asyncio
from types import SimpleNamespace

import pytest
from sqlmodel import select

from qqbot.api.routes_status import get_command_stats
from qqbot.config import NoPrefixConfig, Settings
from qqbot.framework.bus import EventBus
from qqbot.framework import dispatcher as dispatcher_module
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.normalizer import EventNormalizer
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

PLUGIN_MAIN = '''
from qqbot.plugin import Plugin, on_command


class P(Plugin):
    @on_command("menu")
    async def menu(self, ctx):
        ctx.framework.records.append("menu")

    @on_command("secret", permission="superuser")
    async def secret(self, ctx):
        ctx.framework.records.append("secret")
'''


def _write_command_plugin(root):
    d = root / "statpkg"
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.toml").write_text(
        '[plugin]\nname = "statpkg"\nversion = "1.0"\n', encoding="utf-8"
    )
    (d / "main.py").write_text(PLUGIN_MAIN, encoding="utf-8")
    return d


@pytest.fixture
def env(tmp_path):
    """真实 PluginManager + 真实 Dispatcher（沿 test_mention_strip 的驱动方式）。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    records = []

    bus = EventBus()
    framework = SimpleNamespace(bus=bus, records=records)
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    _write_command_plugin(plugins_dir)

    manager = PluginManager(str(plugins_dir), framework=framework)
    asyncio.run(manager.load_all())

    settings = Settings(command_prefix="/", superusers=[], no_prefix=NoPrefixConfig())
    reply_manager = SimpleNamespace(create_context=lambda *a, **k: None)
    dispatcher = Dispatcher(bus, reply_manager, plugin_manager=manager, settings=settings)
    dispatcher.framework = framework

    yield SimpleNamespace(
        manager=manager,
        dispatcher=dispatcher,
        records=records,
        tmp=tmp_path,
    )
    storage_db._engine = before


def _msg(content, openid="SENDER", msg_id="MSG1"):
    return SimpleNamespace(
        author=SimpleNamespace(member_openid=openid),
        group_openid="G1",
        id=msg_id,
        event_id="EVT-" + msg_id,
        content=content,
        timestamp=None,
        attachments=None,
        mentions=None,
        raw={"author": {"member_openid": openid}},
    )


def _hit(env, content, openid="SENDER"):
    return asyncio.run(
        env.dispatcher.dispatch(EventNormalizer.from_group(_msg(content, openid=openid)))
    )


def _all_stats() -> list[storage_models.CommandStat]:
    with storage_db.get_session() as session:
        return list(
            session.exec(select(storage_models.CommandStat).order_by(storage_models.CommandStat.id)).all()
        )


# ---------- 计数行为 ----------


def test_count_increments_and_last_used_at_grows(env, monkeypatch):
    class _FakeTime:
        def __init__(self) -> None:
            self.t = 1000

        def time(self) -> int:
            return self.t

    fake = _FakeTime()
    monkeypatch.setattr(dispatcher_module, "time", fake)

    r = _hit(env, "/menu")
    assert r.matched == "menu"
    rows = _all_stats()
    assert len(rows) == 1 and rows[0].plugin == "statpkg" and rows[0].command == "menu"
    assert rows[0].count == 1 and rows[0].last_used_at == 1000

    fake.t = 2000
    _hit(env, "/menu")
    rows = _all_stats()
    assert len(rows) == 1, "upsert 应命中同一行（plugin+command 唯一）"
    assert rows[0].count == 2
    assert rows[0].last_used_at == 2000, "last_used_at 应随再次命中递增"


def test_permission_denied_not_counted(env):
    r = _hit(env, "/secret", openid="SENDER")  # SENDER 不是 superuser
    assert r.error == "权限不足"
    assert env.records == [], "被拒命令不应执行"
    assert _all_stats() == [], "权限不足不应计数"


def test_disabled_plugin_not_counted(env):
    asyncio.run(env.manager.disable("statpkg"))
    r = _hit(env, "/menu")
    # disable 会先注销命令（注册表查不到 → 未匹配）；即便命中，「插件已禁用」分支也不进计数
    assert r.matched is None
    assert env.records == []
    assert _all_stats() == [], "禁用插件的命令不应计数（dispatcher 层验证）"


def test_db_failure_does_not_block_command(env, monkeypatch):
    def _boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(storage_db, "get_session", _boom)
    r = _hit(env, "/menu")
    assert r.matched == "menu", "写库炸后命令应照常执行"
    assert r.error is None
    assert env.records == ["menu"]


# ---------- API ----------


def _insert_stat(plugin: str, command: str, count: int, last_used_at: int) -> None:
    with storage_db.get_session() as session:
        session.add(
            storage_models.CommandStat(
                plugin=plugin, command=command, count=count, last_used_at=last_used_at
            )
        )
        session.commit()


def test_api_sorted_by_count_desc_and_limit(env):
    _insert_stat("a", "cmd1", 1, 100)
    _insert_stat("b", "cmd2", 3, 100)
    _insert_stat("c", "cmd3", 2, 100)

    result = asyncio.run(get_command_stats())
    assert [(r["plugin"], r["command"], r["count"]) for r in result] == [
        ("b", "cmd2", 3),
        ("c", "cmd3", 2),
        ("a", "cmd1", 1),
    ]
    assert set(result[0].keys()) == {"plugin", "command", "count", "last_used_at"}

    top1 = asyncio.run(get_command_stats(limit=1))
    assert [(r["plugin"], r["count"]) for r in top1] == [("b", 3)], "limit 应生效"


def test_api_empty_db_returns_empty_list(env):
    assert asyncio.run(get_command_stats()) == []
