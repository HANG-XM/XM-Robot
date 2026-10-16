"""多文件插件：加载、类选择、模块命名、卸载清理、卸载后重载生效。

覆盖 loader 的包式加载（`submodule_search_locations`）：插件目录即包目录，
`from .helper import x` / `from .handlers.msg import y` 必须能解析，且子模块
要能被整体卸载（只清 main.py 会让 helper.py 的改动在重载后不生效）。
"""

import os
import sys
from pathlib import Path

import pytest

from qqbot.command.registry import CommandRegistry
from qqbot.plugin.loader import _MODULE_PREFIX, load_plugin, unload_module

DEMO_TOML = """
[plugin]
name = "demo"
version = "1.0"
description = "多文件演示"

[permissions]
require = ["active_message"]

[config]
greeting = "你好"
"""

DEMO_MAIN = """
from qqbot.plugin import (
    EVENT_GROUP_MEMBER_ADD,
    EVENT_GROUP_MEMBER_QUIT,
    Plugin,
    on_command,
    on_event,
)
from .handlers.msg import WelcomeHandler
from .helper import format_greeting


class DemoPlugin(WelcomeHandler):
    @on_command("demo")
    async def demo(self, ctx):
        await ctx.reply(format_greeting(self.config.get("greeting", "")))

    @on_event(EVENT_GROUP_MEMBER_ADD, EVENT_GROUP_MEMBER_QUIT)
    async def member(self, ctx):
        await ctx.send_group("member:" + ctx.event_type)
"""

DEMO_HELPER = """
def format_greeting(text):
    return f"<{text}>"
"""

DEMO_HANDLERS_MSG = """
from qqbot.plugin import Plugin


class WelcomeHandler(Plugin):
    pass
"""


def make_plugin(root: Path, name: str = "demo", toml: str = DEMO_TOML, helper: str = DEMO_HELPER) -> Path:
    """在 root/name 下生成一个多文件插件目录。"""
    d = root / name
    (d / "handlers").mkdir(parents=True)
    text = toml
    if name != "demo":
        text = toml.replace('name = "demo"', f'name = "{name}"')
    (d / "plugin.toml").write_text(text, encoding="utf-8")
    (d / "main.py").write_text(DEMO_MAIN, encoding="utf-8")
    (d / "helper.py").write_text(helper.strip() + "\n", encoding="utf-8")
    (d / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (d / "handlers" / "msg.py").write_text(DEMO_HANDLERS_MSG, encoding="utf-8")
    return d


def test_relative_imports_and_module_names(tmp_path):
    """相对导入（同目录 + 子包）可用；子模块名带插件前缀。"""
    d = make_plugin(tmp_path)
    plugin = load_plugin(d, framework=None, registry=CommandRegistry())

    assert plugin.name == "demo"
    assert plugin.commands == ["demo"]
    assert plugin.config == {"greeting": "你好"}
    assert plugin.permissions == ["active_message"]
    prefix = f"{_MODULE_PREFIX}demo"
    for key in (prefix, f"{prefix}.helper", f"{prefix}.handlers", f"{prefix}.handlers.msg"):
        assert key in sys.modules, key
    unload_module("demo")


def test_events_metadata_collected(tmp_path):
    """@on_event 会被扫描进 instance.events（去重并排序）。"""
    d = make_plugin(tmp_path)
    plugin = load_plugin(d, framework=None, registry=CommandRegistry())
    assert plugin.events == ["group_member_add", "group_member_quit"]
    unload_module("demo")


def test_class_selection_prefers_class_defined_in_main(tmp_path):
    """未写 class 时，优先取定义在 main.py 内的子类（而不是 import 进来的基类）。"""
    d = make_plugin(tmp_path)
    plugin = load_plugin(d, framework=None, registry=CommandRegistry())
    assert type(plugin).__name__ == "DemoPlugin"
    unload_module("demo")


def test_class_selection_explicit_wins(tmp_path):
    """plugin.toml 写了 class 时以它为准。"""
    d = make_plugin(tmp_path)
    (d / "plugin.toml").write_text(
        DEMO_TOML.replace('description = "多文件演示"', 'description = "多文件演示"\nclass = "WelcomeHandler"'),
        encoding="utf-8",
    )
    plugin = load_plugin(d, framework=None, registry=CommandRegistry())
    assert type(plugin).__name__ == "WelcomeHandler"
    # 显式指定后没有命令（该基类没有 @on_command）
    assert plugin.commands == []
    unload_module("demo")


def test_class_selection_invalid_explicit_raises(tmp_path):
    """class 写错 → 加载失败并说明原因（插件会被跳过而不是静默换类）。"""
    d = make_plugin(tmp_path)
    (d / "plugin.toml").write_text(
        DEMO_TOML.replace('description = "多文件演示"', 'description = "多文件演示"\nclass = "Nope"'),
        encoding="utf-8",
    )
    with pytest.raises(TypeError, match="Nope"):
        load_plugin(d, framework=None, registry=CommandRegistry())
    unload_module("demo")


def test_unload_removes_all_submodules(tmp_path):
    """卸载必须清掉整组子模块。"""
    d = make_plugin(tmp_path)
    load_plugin(d, framework=None, registry=CommandRegistry())
    prefix = f"{_MODULE_PREFIX}demo"
    assert any(k.startswith(prefix) for k in sys.modules)
    unload_module("demo")
    assert not [k for k in sys.modules if k.startswith(prefix)]


def test_unload_does_not_touch_similar_name(tmp_path):
    """前缀匹配必须带 `.`：卸载 demo 不能误清 demox 的模块。"""
    make_plugin(tmp_path, name="demo")
    make_plugin(tmp_path, name="demox")
    load_plugin(tmp_path / "demo", framework=None, registry=CommandRegistry())
    load_plugin(tmp_path / "demox", framework=None, registry=CommandRegistry())

    unload_module("demo")

    assert f"{_MODULE_PREFIX}demo" not in sys.modules
    assert f"{_MODULE_PREFIX}demox" in sys.modules
    assert f"{_MODULE_PREFIX}demox.helper" in sys.modules
    unload_module("demox")


def test_unload_then_load_picks_up_helper_change(tmp_path):
    """改 helper.py 后重新加载：新代码必须生效（旧的子模块已被清掉）。"""
    d = make_plugin(tmp_path)
    load_plugin(d, framework=None, registry=CommandRegistry())
    unload_module("demo")

    (d / "helper.py").write_text(
        'def format_greeting(text):\n    return f">>{text}<<\\n"\n', encoding="utf-8"
    )
    plugin = load_plugin(d, framework=None, registry=CommandRegistry())
    from qqbot_plugin_demo.helper import format_greeting

    assert format_greeting("x").startswith(">>x<<")
    unload_module("demo")
    del plugin


def _dir_has_fresh_finder(d: Path) -> bool:
    """该目录在 sys.path_importer_cache 里是否挂着 _FreshSourceLoader（两边 normcase）。"""
    target = os.path.normcase(os.path.abspath(str(d)))
    for key, finder in list(sys.path_importer_cache.items()):
        if os.path.normcase(os.path.abspath(key)) != target:
            continue
        for item in getattr(finder, "_loaders", []):
            if isinstance(item, tuple) and len(item) == 2:
                if getattr(item[1], "__name__", "") == "_FreshSourceLoader":
                    return True
    return False


def test_rename_reload_keeps_fresh_finder(tmp_path):
    """改名重载：卸旧名后该目录必须仍挂 fresh finder（新名插件还在用）。

    回归 D13：unload_module 曾无条件摘除目录 finder，改名重载会让新名插件
    所在的目录永久失去 .pyc 加固（之后同秒等长编辑会静默跑旧代码）。
    """
    make_plugin(tmp_path, name="old")
    make_plugin(tmp_path, name="new")

    # 两个不同名的插件指向**同一个目录**（模拟改名重载的中间态）
    d = tmp_path / "old"
    load_plugin(d, framework=None, registry=CommandRegistry())
    # 用同一目录、另一个名字加载，模拟「新名已在用该目录」
    from qqbot.plugin.loader import _load_module

    _load_module("new", d / "main.py")

    unload_module("old")

    assert _dir_has_fresh_finder(d), "改名重载后目录丢失 fresh finder（D13 未修）"
    unload_module("new")
    assert not _dir_has_fresh_finder(d), "全部卸载后仍残留 finder"
