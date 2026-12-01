"""插件配置表单 schema + 差异覆盖（0.3.30）。

- loader 从 plugin.toml [config.schema] 读字段说明；"schema" 是保留键，不进默认值
- 坏 schema 字段逐个丢弃 + warning，不整段丢弃、不静默
- PUT /config 是**差异覆盖**：与 toml 默认值相同的键不落库 —— 插件升级改默认值时
  未被用户改过的键自动跟随（旧行为整份快照落库，默认值一经保存就被锁死）
- schema 类型校验（int/float/bool/string/text/select + min/max）
- DELETE /config 恢复默认：清 KV 覆盖，配置回退 toml
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from qqbot.api import routes_plugins
from qqbot.command.registry import CommandRegistry
from qqbot.plugin.loader import unload_module
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db
from qqbot.storage.kv import KVStore

PLUGIN_MAIN = '''
from qqbot.plugin import Plugin, on_command


class P(Plugin):
    @on_command("demo_cmd")
    async def demo(self, ctx):
        await ctx.reply("demo")
'''


def make_plugin(tmp_path: Path, name: str, toml_extra: str) -> Path:
    d = tmp_path / "plugins" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.toml").write_text(
        f'[plugin]\nname = "{name}"\nversion = "1.0"\ndescription = "demo"\n\n'
        f'[permissions]\nrequire = ["reply"]\n\n[config]\n{toml_extra}',
        encoding="utf-8",
    )
    (d / "main.py").write_text(PLUGIN_MAIN, encoding="utf-8")
    return d


SCHEMA_TOML = '''# 表单说明
threshold = 10
greeting = "你好"
ratio = 0.5
on = true
mode = "fast"

[config.schema.threshold]
type = "int"
title = "阈值"
min = 0
max = 100

[config.schema.greeting]
type = "string"
title = "问候语"

[config.schema.ratio]
type = "float"
title = "比例"
min = 0
max = 1

[config.schema.on]
type = "bool"
title = "开关"

[config.schema.mode]
type = "select"
title = "模式"
options = ["fast", "slow"]
'''


@pytest.fixture()
def manager(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    pm = PluginManager(str(tmp_path / "plugins"), framework=None)
    yield pm
    storage_db._engine = before
    pm.plugins.clear()
    pm.plugin_dirs.clear()
    for name in list(pm.plugins):
        unload_module(name)


def _request(pm):
    return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(plugin_manager=pm)))


def _load(pm, tmp_path, name, toml_extra):
    make_plugin(tmp_path, name, toml_extra)
    loaded = asyncio.run(pm.load_new())
    assert loaded["loaded"] == [name]
    return pm.plugins[name]


def test_loader_reads_schema_and_keeps_it_out_of_defaults(manager, tmp_path):
    """[config.schema] 进 config_schema；"schema" 保留键不混进默认值。"""
    plugin = _load(manager, tmp_path, "cfg_a", SCHEMA_TOML)
    assert set(plugin.config) == {"threshold", "greeting", "ratio", "on", "mode"}
    assert "schema" not in plugin.config
    assert set(plugin.config_schema) == {"threshold", "greeting", "ratio", "on", "mode"}
    assert plugin.config_schema["mode"]["options"] == ["fast", "slow"]
    assert plugin.config_schema["threshold"]["min"] == 0


def test_bad_schema_field_dropped_but_rest_kept(manager, tmp_path):
    """写错 type 的字段丢弃 + 其余字段保留（不整段丢、不静默换结果）。"""
    toml = SCHEMA_TOML + '''
[config.schema.broken]
type = "colour"
title = "坏字段"
'''
    plugin = _load(manager, tmp_path, "cfg_b", toml)
    assert "broken" not in plugin.config_schema
    assert set(plugin.config_schema) == {"threshold", "greeting", "ratio", "on", "mode"}


def test_put_stores_only_overrides(manager, tmp_path):
    """与默认值相同的键不落库；改过的键落库且合并后生效。"""
    plugin = _load(manager, tmp_path, "cfg_c", SCHEMA_TOML)
    body = {"threshold": 10, "greeting": "你好呀", "ratio": 0.5, "on": False, "mode": "slow"}
    res = asyncio.run(routes_plugins.put_plugin_config("cfg_c", body, _request(manager)))
    assert res["ok"] is True
    # 只有 on / mode / greeting 三个键偏离默认值
    assert res["overrides"] == ["greeting", "mode", "on"]
    kv = KVStore("plugin_config:cfg_c", storage_db)
    stored = kv.get("config")
    assert set(stored) == {"greeting", "mode", "on"}
    assert plugin.config["threshold"] == 10  # 未覆盖键仍可读（来自 toml 默认）


def test_default_upgrade_follows_new_toml_after_reload(manager, tmp_path):
    """核心场景：用户只改过 A；插件新版本改了 B 的默认值 → 重载后 B 跟新默认走。"""
    plugin = _load(manager, tmp_path, "cfg_d", SCHEMA_TOML)
    asyncio.run(
        routes_plugins.put_plugin_config(
            "cfg_d", {"threshold": 42, "greeting": "你好", "ratio": 0.5, "on": True, "mode": "fast"},
            _request(manager),
        )
    )
    assert plugin.config["threshold"] == 42
    kv = KVStore("plugin_config:cfg_d", storage_db)
    assert kv.get("config") == {"threshold": 42}  # 只存用户改过的键

    # 开发者发新版：greeting 默认值换成「新默认」
    make_plugin(tmp_path, "cfg_d", SCHEMA_TOML.replace('greeting = "你好"', 'greeting = "新默认"'))
    res = asyncio.run(manager.reload("cfg_d"))
    assert res["ok"] is True, res
    new_plugin = manager.plugins["cfg_d"]
    assert new_plugin.config["greeting"] == "新默认"  # 未被用户改过 → 跟随升级
    assert new_plugin.config["threshold"] == 42  # 用户改过的键保持覆盖
    stored = kv.get("config")
    assert "threshold" not in stored or stored == {"threshold": 42}


def test_schema_validation_rejects_wrong_type_and_range(manager, tmp_path):
    """int 收字符串拒绝、bool 收 int 拒绝、select 收非法值拒绝、越界拒绝。"""
    _load(manager, tmp_path, "cfg_e", SCHEMA_TOML)
    req = _request(manager)
    with pytest.raises(HTTPException) as ei:
        asyncio.run(routes_plugins.put_plugin_config(
            "cfg_e", {"threshold": "10", "greeting": "x", "ratio": 0.5, "on": True, "mode": "fast"}, req))
    assert ei.value.status_code == 400
    with pytest.raises(HTTPException):
        asyncio.run(routes_plugins.put_plugin_config(
            "cfg_e", {"threshold": 1, "greeting": "x", "ratio": 0.5, "on": 1, "mode": "fast"}, req))
    with pytest.raises(HTTPException):
        asyncio.run(routes_plugins.put_plugin_config(
            "cfg_e", {"threshold": 1, "greeting": "x", "ratio": 0.5, "on": True, "mode": "medium"}, req))
    with pytest.raises(HTTPException):
        asyncio.run(routes_plugins.put_plugin_config(
            "cfg_e", {"threshold": 999, "greeting": "x", "ratio": 0.5, "on": True, "mode": "fast"}, req))
    # bool 收 bool 放行（isinstance(bool, int) 为真，专门防这个把 bool 当 int 放过）


def test_bool_not_accepted_for_int(manager, tmp_path):
    """True == 1 的类型陷阱：int 字段收 True 必须拒绝。"""
    _load(manager, tmp_path, "cfg_f", SCHEMA_TOML)
    with pytest.raises(HTTPException):
        asyncio.run(routes_plugins.put_plugin_config(
            "cfg_f", {"threshold": True, "greeting": "x", "ratio": 0.5, "on": True, "mode": "fast"},
            _request(manager)))


def test_reset_config_clears_overrides(manager, tmp_path):
    """恢复默认：KV 覆盖清空，配置回退 toml。"""
    plugin = _load(manager, tmp_path, "cfg_g", SCHEMA_TOML)
    asyncio.run(routes_plugins.put_plugin_config(
        "cfg_g", {"threshold": 42, "greeting": "改过", "ratio": 0.5, "on": True, "mode": "fast"},
        _request(manager)))
    assert plugin.config["threshold"] == 42
    res = asyncio.run(routes_plugins.reset_plugin_config("cfg_g", _request(manager)))
    assert res["ok"] is True
    kv = KVStore("plugin_config:cfg_g", storage_db)
    assert kv.get("config") is None
    assert plugin.config["threshold"] == 10
    assert plugin.config["greeting"] == "你好"


def test_no_schema_plugin_json_passthrough(manager, tmp_path):
    """没写 schema 的插件：JSON 原样保存，额外键（不在默认值里）也作为覆盖落库。"""
    plugin = _load(manager, tmp_path, "cfg_h", "a = 1\n")
    res = asyncio.run(routes_plugins.put_plugin_config(
        "cfg_h", {"a": 1, "extra_key": "自由扩展"}, _request(manager)))
    assert res["ok"] is True
    assert res["overrides"] == ["extra_key"]  # a 与默认值相同 → 不落库
    assert plugin.config["extra_key"] == "自由扩展"
    assert plugin.config["a"] == 1


def test_get_returns_config_defaults_schema(manager, tmp_path):
    """GET 返回三件套，前端表单与「默认值」标记都靠它。"""
    _load(manager, tmp_path, "cfg_i", SCHEMA_TOML)
    out = asyncio.run(routes_plugins.get_plugin_config("cfg_i", _request(manager)))
    assert set(out) == {"config", "defaults", "schema"}
    assert out["defaults"]["threshold"] == 10
    assert out["schema"]["mode"]["type"] == "select"
    assert out["config"] == out["defaults"]  # 没保存过 → 生效值就是默认值


GROUP_TOML = '''# 分组说明
speed = 3
name = "机器人"
tag = "a"

[config.schema.speed]
type = "int"
title = "速度"
group = "运行参数"

[config.schema.name]
type = "string"
title = "名字"
group = "展示"

[config.schema.tag]
type = "string"
title = "标签"
'''


def test_group_preserved_in_schema(manager, tmp_path):
    """group 声明原样透传到 schema，前端按组聚合就靠它；没写 group 的字段没有该键。"""
    _load(manager, tmp_path, "cfg_g", GROUP_TOML)
    out = asyncio.run(routes_plugins.get_plugin_config("cfg_g", _request(manager)))
    assert out["schema"]["speed"]["group"] == "运行参数"
    assert out["schema"]["name"]["group"] == "展示"
    assert "group" not in out["schema"]["tag"]


def test_group_not_in_defaults_or_overrides(manager, tmp_path):
    """group 是展示元数据：不进默认值、也不该被保存进 KV 覆盖。"""
    plugin = _load(manager, tmp_path, "cfg_g2", GROUP_TOML)
    assert "speed" in plugin.config and "group" not in plugin.config
    asyncio.run(routes_plugins.put_plugin_config("cfg_g2", {"speed": 9}, _request(manager)))
    kv = KVStore("plugin_config:cfg_g2", storage_db)
    assert kv.get("config") == {"speed": 9}


@pytest.mark.parametrize("bad", ['""', '"   "', '["运行", "参数"]', "7"])
def test_bad_group_dropped_field_kept(manager, tmp_path, bad):
    """group 非非空字符串 → 只丢 group 键（字段保留，落默认组），字段本体不丢。"""
    body = GROUP_TOML.replace('group = "运行参数"', f"group = {bad}")
    _load(manager, tmp_path, "cfg_g3", body)
    out = asyncio.run(routes_plugins.get_plugin_config("cfg_g3", _request(manager)))
    assert "group" not in out["schema"]["speed"]
    assert out["schema"]["speed"]["type"] == "int"


def test_subgroup_preserved_and_not_stored(manager, tmp_path):
    """subgroup（组内小组）透传 schema、不进默认值、保存也不落 KV。"""
    body = GROUP_TOML.replace(
        '[config.schema.speed]\ntype = "int"',
        '[config.schema.speed]\nsubgroup = "速度档"\ntype = "int"',
    )
    plugin = _load(manager, tmp_path, "cfg_s", body)
    assert plugin.config_schema["speed"]["subgroup"] == "速度档"
    assert "subgroup" not in plugin.config
    asyncio.run(routes_plugins.put_plugin_config("cfg_s", {"speed": 5}, _request(manager)))
    kv = KVStore("plugin_config:cfg_s", storage_db)
    assert kv.get("config") == {"speed": 5}


@pytest.mark.parametrize("bad", ['""', '"   "', '["a", "b"]', "3"])
def test_bad_subgroup_dropped_field_kept(manager, tmp_path, bad):
    """subgroup 非非空字符串 → 只丢 subgroup 声明，字段本体与 group 都保留。"""
    body = GROUP_TOML.replace(
        '[config.schema.speed]\ntype = "int"',
        f'[config.schema.speed]\nsubgroup = {bad}\ntype = "int"',
    )
    _load(manager, tmp_path, "cfg_s2", body)
    out = asyncio.run(routes_plugins.get_plugin_config("cfg_s2", _request(manager)))
    assert "subgroup" not in out["schema"]["speed"]
    assert out["schema"]["speed"]["group"] == "运行参数"
    assert out["schema"]["speed"]["type"] == "int"
