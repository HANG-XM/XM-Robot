"""插件加载器：读取 plugin.toml，动态加载 main.py，注册命令。"""

import importlib.util
import sys
import tomllib
from pathlib import Path
from types import ModuleType
from typing import Any

from qqbot.command.registry import CommandRegistry
from qqbot.logging import get_logger
from qqbot.plugin import Plugin

log = get_logger("plugin.loader")


def load_plugin(
    plugin_dir: Path,
    framework: Any,
    registry: CommandRegistry,
) -> Plugin:
    """加载单个插件目录，返回填充好元数据的 Plugin 实例。

    目录结构：
        plugin_dir/
            plugin.toml   # [plugin] name/version/description，require = [...]
            main.py       # 含 Plugin 子类
    """
    plugin_dir = Path(plugin_dir)
    toml_path = plugin_dir / "plugin.toml"
    main_path = plugin_dir / "main.py"
    if not toml_path.is_file():
        raise FileNotFoundError(f"缺少 plugin.toml：{plugin_dir}")
    if not main_path.is_file():
        raise FileNotFoundError(f"缺少 main.py：{plugin_dir}")

    data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    meta = data.get("plugin", {})
    name = meta.get("name") or plugin_dir.name
    # 权限声明在 [permissions] 段：require = [...]
    permissions = list(data.get("permissions", {}).get("require") or [])
    config_defaults = dict(data.get("config", {}))

    module = _load_module(name, main_path)
    plugin_cls = _find_plugin_class(module, name)

    instance = plugin_cls()
    instance.name = name
    instance.version = meta.get("version", "")
    instance.description = meta.get("description", "")
    instance.permissions = permissions
    instance.config = config_defaults
    instance.plugin_dir = plugin_dir  # type: ignore[attr-defined]

    commands = _register_commands(instance, name, registry)
    instance.commands = commands
    log.info("插件已加载：{} v{}，命令：{}，权限：{}", name, instance.version, commands, permissions)
    return instance


def unload_module(name: str) -> None:
    """从 sys.modules 移除插件模块，供热重载后重新加载。"""
    sys.modules.pop(f"qqbot_plugin_{name}", None)


def _load_module(name: str, main_path: Path) -> ModuleType:
    """用 importlib 以独立模块名加载插件 main.py。"""
    module_name = f"qqbot_plugin_{name}"
    spec = importlib.util.spec_from_file_location(module_name, main_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法创建模块 spec：{main_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _find_plugin_class(module: ModuleType, name: str) -> type[Plugin]:
    """在模块中查找 Plugin 子类（排除基类本身）。"""
    for value in vars(module).values():
        if isinstance(value, type) and issubclass(value, Plugin) and value is not Plugin:
            return value
    raise TypeError(f"插件 {name} 的 main.py 中未找到 Plugin 子类")


def _register_commands(
    instance: Plugin,
    plugin_name: str,
    registry: CommandRegistry,
) -> list[str]:
    """扫描实例上带 _command_meta 的方法并注册到命令表。"""
    commands: list[str] = []
    for attr_name in dir(instance):
        method = getattr(instance, attr_name)
        meta = getattr(method, "_command_meta", None)
        if not meta:
            continue
        registry.register(
            name=meta["name"],
            aliases=meta["aliases"],
            handler=method,
            plugin_name=plugin_name,
            permission=meta["permission"],
        )
        commands.append(meta["name"])
    return commands
