"""审计日志接线：五类操作点 + record 兜底 + /api/audit 查询。

- 五类接线点：plugin 生命周期 / active 发送 / config 写入导入 / blacklist / storage 清理
- record 写库失败（_write 抛错）→ 主操作照常成功、不抛异常
- API 分页、action 精确过滤、detail 反序列化为合法 JSON
"""

import asyncio
from types import SimpleNamespace

import pytest
from sqlmodel import select

from qqbot.api.routes_audit import list_audit
from qqbot.api.routes_blacklist import AddBody, add_blacklist, remove_blacklist
from qqbot.api.routes_config import ConfigBody, ImportBody, import_config, put_config
from qqbot.api.routes_storage import CleanupBody, storage_cleanup
from qqbot.framework import audit as audit_module
from qqbot.framework.active_service import ActiveMessageService
from qqbot.framework.blacklist import Blacklist
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

PLUGIN_MAIN = '''
from qqbot.plugin import Plugin


class P(Plugin):
    pass
'''


class FakeApi:
    async def post_group_message(self, **kw):
        return {"id": "R1"}

    async def post_c2c_message(self, **kw):
        return {"id": "R2"}


@pytest.fixture
def env(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    d = tmp_path / "plugins" / "audplugin"
    d.mkdir(parents=True)
    (d / "plugin.toml").write_text(
        '[plugin]\nname = "audplugin"\nversion = "1.0"\n', encoding="utf-8"
    )
    (d / "main.py").write_text(PLUGIN_MAIN, encoding="utf-8")
    manager = PluginManager(str(tmp_path / "plugins"), framework=SimpleNamespace())
    asyncio.run(manager.load_all())
    yield SimpleNamespace(manager=manager, tmp=tmp_path)
    storage_db._engine = before


def _audit_rows() -> list[storage_models.AuditLog]:
    with storage_db.get_session() as session:
        return list(
            session.exec(
                select(storage_models.AuditLog).order_by(storage_models.AuditLog.id)
            ).all()
        )


def _insert_audit(action: str, created_at: int, detail: str = "", target_id: str | None = None):
    with storage_db.get_session() as session:
        row = storage_models.AuditLog(
            action=action, created_at=created_at, detail=detail, target_id=target_id
        )
        session.add(row)
        session.commit()


# ---------- 接线点 1：插件生命周期 ----------


def test_plugin_lifecycle_audited(env):
    manager = env.manager
    assert asyncio.run(manager.disable("audplugin")) == {"ok": True}
    assert asyncio.run(manager.enable("audplugin")) == {"ok": True}
    assert asyncio.run(manager.reload("audplugin")) == {"ok": True}

    rows = _audit_rows()
    assert [(r.action, r.target_id) for r in rows] == [
        ("plugin.disable", "audplugin"),
        ("plugin.enable", "audplugin"),
        ("plugin.reload", "audplugin"),
    ], "三个生命周期操作各产生一条审计"


# ---------- 接线点 2：主动消息 ----------


def test_active_send_actions_audited(env):
    svc = ActiveMessageService(FakeApi(), storage_db)
    asyncio.run(svc.send_group("G1", "hello"))
    asyncio.run(svc.send_c2c("U1", "hi"))
    asyncio.run(svc.wakeup("U2", "yo"))

    rows = _audit_rows()
    assert [(r.action, r.target_id, r.scene) for r in rows] == [
        ("active.send_group", "G1", "group"),
        ("active.send_c2c", "U1", "c2c"),
        ("active.wakeup", "U2", "c2c"),
    ], "三个主动消息 action 各一条，目标与场景正确"


# ---------- 接线点 3：配置写入 / 导入 ----------


def test_config_actions_audited(env, monkeypatch):
    cfg = env.tmp / "config.toml"
    monkeypatch.setattr("qqbot.api.routes_config.CONFIG_PATH", cfg)

    r = asyncio.run(put_config(ConfigBody(command_prefix="!")))
    assert r["saved"] is True
    r = asyncio.run(import_config(ImportBody(content='appid = "123"\n')))
    assert r["ok"] is True

    rows = _audit_rows()
    assert [r.action for r in rows][-2:] == ["config.update", "config.import"]


# ---------- 接线点 4：黑名单 ----------


def test_blacklist_actions_audited(env):
    bl = Blacklist(storage_db)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(blacklist=bl)))

    assert asyncio.run(add_blacklist(AddBody(id="BAD-OPENID"), request)) == {"ok": True}
    assert asyncio.run(remove_blacklist("BAD-OPENID", request)) == {"ok": True}

    rows = _audit_rows()
    assert [(r.action, r.target_id) for r in rows][-2:] == [
        ("blacklist.add", "BAD-OPENID"),
        ("blacklist.remove", "BAD-OPENID"),
    ]


# ---------- 接线点 5：存储清理 ----------


def test_storage_cleanup_audited(env):
    r = asyncio.run(storage_cleanup(CleanupBody(type="database", confirm=True)))
    assert "tables" in r

    rows = _audit_rows()
    assert rows[-1].action == "storage.cleanup"
    assert isinstance(rows[-1].detail, str) and "tables" in rows[-1].detail, "detail 应带 tables 计数"


# ---------- record 兜底：写库炸不影响主操作 ----------


def test_audit_failure_does_not_block_main_op(env, monkeypatch):
    async def _boom(*a, **k):
        raise RuntimeError("db down")

    monkeypatch.setattr(audit_module, "_write", _boom)
    r = asyncio.run(env.manager.disable("audplugin"))
    assert r == {"ok": True}, "审计写库失败时插件禁用应照常成功"
    assert asyncio.run(env.manager.enable("audplugin")) == {"ok": True}
    assert _audit_rows() == [], "写库炸不应留下半条审计记录"


# ---------- /api/audit ----------


def test_audit_api_pagination_action_filter_and_detail_json(env):
    _insert_audit("a1", created_at=100)
    _insert_audit("a2", created_at=200)
    _insert_audit("a1", created_at=300, target_id="T9")

    # 全量：created_at desc
    r = asyncio.run(list_audit())
    assert r["total"] == 3
    assert [(i["action"], i["created_at"]) for i in r["items"]] == [
        ("a1", 300),
        ("a2", 200),
        ("a1", 100),
    ]

    # action 精确过滤
    r = asyncio.run(list_audit(action="a1"))
    assert r["total"] == 2 and all(i["action"] == "a1" for i in r["items"])
    assert r["items"][0]["target_id"] == "T9"

    # 分页
    r = asyncio.run(list_audit(page=2, page_size=2))
    assert r["total"] == 3 and len(r["items"]) == 1
    assert r["page"] == 2 and r["page_size"] == 2

    # detail 反序列化为合法 JSON
    _insert_audit("with.detail", created_at=400, detail='{"k": 1, "中文": "值"}')
    r = asyncio.run(list_audit(action="with.detail"))
    assert r["items"][0]["detail"] == {"k": 1, "中文": "值"}
