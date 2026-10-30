"""插件禁用状态跨进程记忆（KV namespace=framework / key=disabled_plugins）。

背景：`_enabled` 原来是纯内存字典，重启后 `load_all` 一律 `setdefault(True)` ——
用户点过「禁用」的插件会自己活过来，且界面和日志都没有任何提示。

这里的每条测试都对应一个**真会咬人的分支**，不是为覆盖率凑数：

| 场景 | 不做会怎样 |
|---|---|
| 禁用后重启仍是禁用 | 用户以为关掉了，插件悄悄恢复收消息 |
| 禁用插件不跑 on_load | on_load 里建表/订阅总线/发公告的插件，重启白跑一遍 |
| 禁用插件也不跑 on_unload | 没起来就没有收尾这回事；跑了等于对没初始化的实例做清理 |
| 禁用插件不注册命令 | 界面显示禁用、命令照样响应（最坏的一种：看着关了其实没关） |
| 改名后禁用状态跟随 | 重启按旧名比对名单 → 新名被当成启用 |
| 新装插件默认启用 | 装完不响，用户找不到原因 |
"""

import asyncio
from types import SimpleNamespace

import pytest

from qqbot.plugin.manager import KEY_DISABLED, PluginManager
from qqbot.storage import db as storage_db

MAIN_PY = '''
from qqbot.plugin import Plugin, on_command


class P(Plugin):
    @on_command("{cmd}", aliases=["{cmd}-alias"])
    async def run(self, ctx):
        pass

    async def on_load(self, framework):
        self.fw = framework
        framework.events.append("load:" + self.name)

    async def on_unload(self):
        fw = getattr(self, "fw", None)
        if fw is not None:
            fw.events.append("unload:" + self.name)
'''


def _write_plugin(root, name: str, cmd: str | None = None):
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.toml").write_text(
        f'[plugin]\nname = "{name}"\nversion = "1.0"\n', encoding="utf-8"
    )
    (d / "main.py").write_text(
        MAIN_PY.replace("{cmd}", cmd or name), encoding="utf-8"
    )
    return d


@pytest.fixture
def env(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    events: list[str] = []
    framework = SimpleNamespace(bus=None, events=events)
    yield SimpleNamespace(
        dir=plugins_dir, framework=framework, events=events, tmp=tmp_path
    )
    storage_db._engine = before


def _new_manager(env) -> PluginManager:
    """模拟一次「进程重启」：全新的 PluginManager，同一个插件目录与同一个库。"""
    return PluginManager(str(env.dir), framework=env.framework)


def _load(env) -> PluginManager:
    m = _new_manager(env)
    asyncio.run(m.load_all())
    return m


def test_new_plugin_defaults_enabled(env):
    _write_plugin(env.dir, "alpha")
    m = _load(env)
    assert m.is_enabled("alpha") is True
    assert "load:alpha" in env.events


def test_disable_survives_restart(env):
    _write_plugin(env.dir, "alpha")
    m = _load(env)
    asyncio.run(m.disable("alpha"))
    assert m.is_enabled("alpha") is False

    env.events.clear()
    m2 = _load(env)          # 重启
    assert m2.is_enabled("alpha") is False, "禁用状态没记下来，重启就复活了"


def test_disabled_plugin_skips_on_load_and_on_unload_on_restart(env):
    """没跑 on_load 就不该跑 on_unload —— 否则等于对一个没初始化的实例做清理。"""
    _write_plugin(env.dir, "alpha")
    m = _load(env)
    asyncio.run(m.disable("alpha"))

    env.events.clear()
    _load(env)
    assert env.events == [], f"禁用插件在启动时跑了生命周期钩子：{env.events}"


def test_disabled_plugin_has_no_commands(env):
    """界面显示禁用、命令照样响应 = 用户以为关了其实没关。"""
    _write_plugin(env.dir, "alpha", cmd="hello")
    m = _load(env)
    assert m.command_registry.find("hello") is not None

    asyncio.run(m.disable("alpha"))
    assert m.command_registry.find("hello") is None

    m2 = _load(env)          # 重启后再确认一次
    assert m2.command_registry.find("hello") is None


def test_enable_clears_persisted_flag(env):
    _write_plugin(env.dir, "alpha")
    m = _load(env)
    asyncio.run(m.disable("alpha"))

    m2 = _load(env)
    asyncio.run(m2.enable("alpha"))
    assert m2.is_enabled("alpha") is True
    assert m2.command_registry.find("alpha") is not None

    m3 = _load(env)          # 再重启，应该还是启用
    assert m3.is_enabled("alpha") is True


def test_disabled_flag_is_per_plugin(env):
    _write_plugin(env.dir, "alpha")
    _write_plugin(env.dir, "beta")
    m = _load(env)
    asyncio.run(m.disable("alpha"))

    m2 = _load(env)
    assert m2.is_enabled("alpha") is False
    assert m2.is_enabled("beta") is True


def test_reload_rename_moves_persisted_flag(env):
    """插件改名（plugin.toml 的 name 变了，目录不变）：禁用状态要跟着新名。

    否则重启时按旧名比对名单 → 新名不在名单里 → 被当成启用。
    """
    d = _write_plugin(env.dir, "alpha")
    m = _load(env)
    asyncio.run(m.disable("alpha"))

    (d / "plugin.toml").write_text(
        '[plugin]\nname = "alpha2"\nversion = "1.0"\n', encoding="utf-8"
    )
    asyncio.run(m.reload("alpha"))
    assert m.disabled_plugins() == {"alpha2"}

    m2 = _load(env)
    assert m2.is_enabled("alpha2") is False
    assert m2.is_enabled("alpha") is False  # 旧名不该还在列表里


def test_kv_holds_sorted_list(env):
    """落库形态固定成排序后的字符串列表：便于人肉排查，也避免 set 序列化差异。"""
    from qqbot.storage.kv import KVStore

    _write_plugin(env.dir, "beta")
    _write_plugin(env.dir, "alpha")
    m = _load(env)
    asyncio.run(m.disable("beta"))
    asyncio.run(m.disable("alpha"))

    assert KVStore("framework", storage_db).get(KEY_DISABLED) == ["alpha", "beta"]


def test_malformed_kv_falls_back_to_empty(env):
    """KV 里被人手改坏时：按「全启用」处理并告警，不要让启动直接崩。"""
    from qqbot.storage.kv import KVStore

    KVStore("framework", storage_db).set(KEY_DISABLED, {"not": "a list"})
    _write_plugin(env.dir, "alpha")
    m = _load(env)
    assert m.is_enabled("alpha") is True
