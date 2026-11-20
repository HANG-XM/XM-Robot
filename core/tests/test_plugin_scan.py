"""插件运行时扫描加载（load_new）：手动添加插件目录后无需重启框架。

- 只加载「目录还没进过管理器」的新目录：重复扫描幂等
- 已禁用的插件目录必须跳过 —— 扫描不能把禁用插件悄悄拉起来
- 坏目录计入 failed，不影响其他目录
- 目录在、但里面没有 plugin.toml 的普通子目录一律无视
"""

import asyncio
from pathlib import Path

import pytest

from qqbot.command.registry import CommandRegistry
from qqbot.plugin.manager import PluginManager
from qqbot.plugin.loader import unload_module
from qqbot.storage import db as storage_db

PLUGIN_MAIN = '''
from qqbot.plugin import Plugin, on_command


class P(Plugin):
    @on_command("demo_cmd")
    async def demo(self, ctx):
        await ctx.reply("demo")
'''


def make_plugin(tmp_path: Path, name: str) -> Path:
    d = tmp_path / "plugins" / name
    d.mkdir(parents=True)
    (d / "plugin.toml").write_text(
        f'[plugin]\nname = "{name}"\nversion = "1.0"\ndescription = "demo"\n\n'
        '[permissions]\nrequire = ["reply"]\n',
        encoding="utf-8",
    )
    (d / "main.py").write_text(PLUGIN_MAIN, encoding="utf-8")
    return d


@pytest.fixture()
def manager(tmp_path):
    # 插件加载要读 KV 配置（plugin_config 命名空间），storage 引擎必须先就位
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    pm = PluginManager(str(tmp_path / "plugins"), framework=None)
    yield pm
    storage_db._engine = before
    pm.plugins.clear()
    pm.plugin_dirs.clear()
    for name in list(pm.plugins):
        unload_module(name)


def test_load_new_loads_only_new_dirs(tmp_path):
    """先启动期加载 A，再放 B，load_new 只加载 B；再扫一次啥也不载。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    make_plugin(tmp_path, "alpha")
    pm = PluginManager(str(tmp_path / "plugins"), framework=None)
    try:
        asyncio.run(pm.load_all())
        assert set(pm.plugins) == {"alpha"}

        make_plugin(tmp_path, "beta")
        result = asyncio.run(pm.load_new())
        assert result["ok"] is True
        assert result["loaded"] == ["beta"]
        assert result["failed"] == []
        assert set(pm.plugins) == {"alpha", "beta"}

        # 幂等：重复扫描不重复加载（模块重复导入会顶掉同名注册表项）
        result2 = asyncio.run(pm.load_new())
        assert result2["loaded"] == [] and result2["failed"] == []
        assert set(pm.plugins) == {"alpha", "beta"}
    finally:
        storage_db._engine = before
        unload_module("alpha")
        unload_module("beta")


def test_load_new_skips_disabled_plugin_dir(tmp_path):
    """禁用中的插件目录：扫描必须跳过，不能把禁用插件悄悄拉起来。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    make_plugin(tmp_path, "alpha")
    pm = PluginManager(str(tmp_path / "plugins"), framework=None)
    try:
        asyncio.run(pm.load_all())
        asyncio.run(pm.disable("alpha"))
        assert pm.is_enabled("alpha") is False

        make_plugin(tmp_path, "beta")
        result = asyncio.run(pm.load_new())
        assert result["loaded"] == ["beta"]
        assert pm.is_enabled("alpha") is False  # 禁用态没被动过
        assert pm.is_enabled("beta") is True
    finally:
        storage_db._engine = before
        unload_module("alpha")
        unload_module("beta")


def test_load_new_reports_failed_dir(tmp_path):
    """坏插件目录：计入 failed，不挡住同批的好目录。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    make_plugin(tmp_path, "good")
    bad = tmp_path / "plugins" / "badone"
    bad.mkdir()
    (bad / "plugin.toml").write_text('[plugin]\nname = "badone"\n', encoding="utf-8")
    # 缺 main.py → load_plugin 抛 FileNotFoundError → _load_one 返回 None

    pm = PluginManager(str(tmp_path / "plugins"), framework=None)
    try:
        result = asyncio.run(pm.load_new())
        assert result["loaded"] == ["good"]
        assert result["failed"] == ["badone"]
        assert "good" in pm.plugins and "badone" not in pm.plugins
    finally:
        storage_db._engine = before
        unload_module("good")


def test_load_new_ignores_dirs_without_toml(tmp_path):
    """没有 plugin.toml 的子目录（如 _db_backup、data）不是插件，直接无视。"""
    (tmp_path / "plugins" / "not_a_plugin").mkdir(parents=True)
    (tmp_path / "plugins" / "not_a_plugin" / "main.py").write_text("x = 1\n", encoding="utf-8")
    pm = PluginManager(str(tmp_path / "plugins"), framework=None)
    result = asyncio.run(pm.load_new())
    assert result["loaded"] == [] and result["failed"] == []
    assert pm.plugins == {}


def test_load_new_missing_plugins_dir():
    pm = PluginManager(str(Path("Z:/definitely/not/exist")), framework=None)
    result = asyncio.run(pm.load_new())
    assert result["ok"] is False
    assert "插件目录不存在" in result["error"]
