"""插件加载器：读取 plugin.toml，动态加载 main.py（支持多文件），注册命令与事件。

多文件约定
----------
插件目录被当作**包目录**加载：模块名 `qqbot_plugin_{插件名}`，`__path__` 指向
插件目录本身。因此插件可以：

    plugin_dir/
        plugin.toml
        main.py            # 入口，必须存在
        helper.py          # from .helper import xxx
        handlers/
            __init__.py    # from .handlers.msg import xxx
            msg.py

子模块会以 `qqbot_plugin_{插件名}.helper` 这样的名字进入 sys.modules，卸载/
热重载时**整组清理**（只清 main.py 会让 helper.py 的改动在重载后不生效）。
"""

import importlib.machinery
import importlib.util
import os
import sys
import tomllib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from qqbot.command.registry import CommandRegistry
from qqbot.logging import get_logger
from qqbot.plugin import Plugin

log = get_logger("plugin.loader")

# 插件模块在 sys.modules 中的前缀（子模块形如 qqbot_plugin_x.helper）
_MODULE_PREFIX = "qqbot_plugin_"

# [config.schema] 每个字段允许的 type（配置表单渲染 + PUT 类型校验共用）
CONFIG_SCHEMA_TYPES = {"string", "int", "float", "bool", "select", "text"}


def _read_config_schema(config_table: dict, name: str) -> dict:
    """从 plugin.toml 的 [config.schema] 读配置字段说明，逐字段校验。

    校验失败的**单个字段**丢弃并记 warning（不整段丢弃、不静默吞）——
    开发者写错一个字段不该让其余字段的表单一起消失。
    """
    raw = config_table.get("schema")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        log.warning("插件 {} 的 [config.schema] 不是表（{}），整个忽略，配置页回退 JSON 模式",
                    name, type(raw).__name__)
        return {}
    schema: dict = {}
    for key, spec in raw.items():
        if not isinstance(spec, dict):
            log.warning("插件 {} 的 config.schema.{} 不是表（{}），该字段丢弃", name, key, type(spec).__name__)
            continue
        ftype = spec.get("type")
        if ftype not in CONFIG_SCHEMA_TYPES:
            log.warning(
                "插件 {} 的 config.schema.{}.type = {!r} 不在 {} 里，该字段丢弃",
                name, key, ftype, sorted(CONFIG_SCHEMA_TYPES),
            )
            continue
        field = {k: spec[k] for k in ("title", "description", "min", "max", "options", "group", "subgroup") if k in spec}
        field["type"] = ftype
        # group / subgroup：配置表单的分组名与组内小组名（0.3.31）。非法值丢掉该键
        # 本身（字段保留，落默认组/散排），不丢字段——分组写错不该让这个字段的表单一起消失。
        for dim in ("group", "subgroup"):
            if dim in field and (not isinstance(field[dim], str) or not field[dim].strip()):
                log.warning("插件 {} 的 config.schema.{}.{} 不是非空字符串（{!r}），丢弃该声明，字段保留",
                            name, key, dim, field[dim])
                del field[dim]
        if ftype == "select":
            options = field.get("options")
            if not isinstance(options, list) or not options:
                log.warning(
                    "插件 {} 的 config.schema.{} 是 select 但 options 缺失/为空，该字段丢弃",
                    name, key,
                )
                continue
        if "min" in field and ftype not in ("int", "float"):
            log.warning("插件 {} 的 config.schema.{}.min 只有数值型用得上（已保留，不校验）", name, key)
        schema[key] = field
    return schema


class _FreshSourceLoader(importlib.machinery.SourceFileLoader):
    """插件源码加载器：每次都从 .py 现编译，**不读、不写 __pycache__**。

    插件走显式 load/reload，热重载要求改完即生效；而 .pyc 按「整秒 mtime +
    文件大小」判新鲜，同秒、等长的改写会命中陈旧字节码，静默跑旧代码。
    """

    def get_code(self, name: str):
        source_path = self.get_filename(name)
        source_bytes = self.get_data(source_path)
        return self.source_to_code(source_bytes, source_path)

    def set_data(self, path: str, data: bytes) -> None:
        # 不为插件生成 .pyc
        return None


def _make_fresh_finder(plugin_dir: str) -> importlib.machinery.FileFinder:
    """目录内 .py 全部走 _FreshSourceLoader（顺序：扩展模块 → 源码 → 裸字节码）。"""
    return importlib.machinery.FileFinder(
        plugin_dir,
        (importlib.machinery.ExtensionFileLoader, importlib.machinery.EXTENSION_SUFFIXES),
        (_FreshSourceLoader, importlib.machinery.SOURCE_SUFFIXES),
        (importlib.machinery.SourcelessFileLoader, importlib.machinery.BYTECODE_SUFFIXES),
    )


@dataclass
class EventHandler:
    """一条事件订阅关系（由 `@on_event` 声明、loader 扫描得到）。"""

    event: str
    plugin_name: str
    handler: Callable[..., Awaitable[None]]


def load_plugin(
    plugin_dir: Path,
    framework: Any,
    registry: CommandRegistry,
) -> Plugin:
    """加载单个插件目录，返回填充好元数据的 Plugin 实例。

    目录结构（后两项可选）：
        plugin_dir/
            plugin.toml   # [plugin] name/version/description/class，[permissions] require=[...]
            main.py       # 含 Plugin 子类（入口，必须存在）
            <其它 .py / 子包>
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
    # [config] 是默认值；其中 "schema" 是保留键（配置字段说明），不算配置项本身
    config_table = dict(data.get("config", {}))
    config_schema = _read_config_schema(config_table, name)
    config_defaults = {k: v for k, v in config_table.items() if k != "schema"}
    if "schema" in data.get("config", {}):
        log.info("插件 {} 使用 [config.schema] 配置表单（{} 个字段）", name, len(config_schema))

    module = _load_module(name, main_path)
    plugin_cls = _find_plugin_class(module, name, meta.get("class"))

    instance = plugin_cls()
    instance.name = name
    instance.version = meta.get("version", "")
    instance.description = meta.get("description", "")
    instance.permissions = permissions
    instance.config = config_defaults
    instance.config_schema = config_schema
    instance.plugin_dir = plugin_dir  # type: ignore[attr-defined]

    commands = _register_commands(instance, name, registry)
    instance.commands = commands
    handlers = collect_event_handlers(instance, name)
    instance.events = sorted({h.event for h in handlers})
    log.info(
        "插件已加载：{} v{}，命令：{}，事件：{}，权限：{}",
        name, instance.version, commands, instance.events, permissions,
    )
    return instance


def collect_event_handlers(instance: Plugin, plugin_name: str) -> list[EventHandler]:
    """扫描实例上带 `_event_meta` 的方法，返回事件处理器列表（不注册）。"""
    handlers: list[EventHandler] = []
    for attr_name in dir(instance):
        method = getattr(instance, attr_name)
        meta = getattr(method, "_event_meta", None)
        if not meta:
            continue
        handlers.extend(
            EventHandler(event=event, plugin_name=plugin_name, handler=method)
            for event in meta["events"]
        )
    return handlers


def unload_module(name: str) -> None:
    """从 sys.modules 移除插件模块**及其全部子模块**，供热重载重新加载。

    前缀匹配必须带 `.`：否则插件 `a` 会误清 `qqbot_plugin_ab` 的模块。
    同时摘掉加载时为插件目录（含子目录）预置的 finder，避免全局缓存残留。
    **但摘除前会判断该目录是否仍被别的插件占用**（改名重载时新名插件已在用同一
    目录），是则把 fresh finder 补回来 —— 否则该目录会永久失去 .pyc 加固。
    """
    module_name = f"{_MODULE_PREFIX}{name}"
    module = sys.modules.get(module_name)
    plugin_dirs = list(getattr(module, "__path__", ()) or ())
    for key in [
        k for k in list(sys.modules)
        if k == module_name or k.startswith(f"{module_name}.")
    ]:
        sys.modules.pop(key, None)
    for top in plugin_dirs:
        top = os.path.normcase(os.path.abspath(top))
        for key in [
            k for k in list(sys.path_importer_cache)
            if os.path.normcase(os.path.abspath(k)) == top
            or os.path.normcase(os.path.abspath(k)).startswith(top + os.sep)
        ]:
            sys.path_importer_cache.pop(key, None)
        # 目录仍被占用（例如改名重载：新名插件已加载、这里正在卸旧名）时必须补回，
        # 否则 importlib 会回落默认 FileFinder，__pycache__ 机制回归，该插件从此
        # 「同秒等长编辑静默跑旧代码」。
        if _dir_still_in_use(top):
            _seed_fresh_finders(Path(top))


def _dir_still_in_use(norm_dir: str) -> bool:
    """判断某个（已 normcase 的）插件目录是否仍被 sys.modules 中的插件包占用。"""
    for mod in list(sys.modules.values()):
        for d in getattr(mod, "__path__", None) or ():
            if os.path.normcase(os.path.abspath(d)) == norm_dir:
                return True
    return False


def _seed_fresh_finders(plugin_dir: Path) -> None:
    """为插件目录及每个子目录挂 _FreshSourceLoader 的 finder。

    子模块（`.helper` / `.handlers.msg`）由 importlib 按父包 `__path__` 经
    path_importer_cache 解析；预置后任意层级的相对导入都绕过 __pycache__。
    """
    top = str(plugin_dir)
    sys.path_importer_cache[top] = _make_fresh_finder(top)
    for sub in sorted(p for p in plugin_dir.rglob("*") if p.is_dir()):
        sys.path_importer_cache[str(sub)] = _make_fresh_finder(str(sub))


def _load_module(name: str, main_path: Path) -> ModuleType:
    """以**包**的形式加载插件 main.py（插件目录即包目录，支持相对导入）。

    `submodule_search_locations` 让 importlib 把它当作包，于是插件内的
    `from .helper import x` / `from .handlers.msg import y` 都能解析。
    入口与子模块统一用 `_FreshSourceLoader`，热重载不命中陈旧 .pyc。
    另外这里会**先清掉上一轮的子模块**：sys.modules 命中缓存时 importlib 直接返回旧
    对象、不再读盘，于是新 main.py 里的 `from . import helper` 会拿到旧代码。
    """
    module_name = f"{_MODULE_PREFIX}{name}"
    plugin_dir = str(main_path.parent)
    # 前缀必须带 `.`：否则插件 `a` 会误清 `ab` 的子模块。
    for key in [
        k for k in list(sys.modules) if k.startswith(f"{module_name}.")
    ]:
        sys.modules.pop(key, None)
    _seed_fresh_finders(main_path.parent)
    loader = _FreshSourceLoader(module_name, str(main_path))
    spec = importlib.util.spec_from_file_location(
        module_name,
        main_path,
        loader=loader,
        submodule_search_locations=[plugin_dir],
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"无法创建模块 spec：{main_path}")
    module = importlib.util.module_from_spec(spec)
    # 必须先入 sys.modules，子模块导入（from .helper import ...）才能找到父包
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def _find_plugin_class(module: ModuleType, name: str, explicit: str | None = None) -> type[Plugin]:
    """在模块中查找 Plugin 子类（排除基类本身）。

    多文件插件的 main.py 会把其它模块里的类 import 进来，因此候选可能不止一个：
    1. plugin.toml 写了 `[plugin] class = "XxxPlugin"` 时按名字取（推荐写法）；
    2. 否则优先取**定义在本模块内**的类（`cls.__module__ == module.__name__`）；
    3. 仍不唯一时取第一个并记 warning（保持旧行为，不静默换目标）。
    """
    if explicit:
        cls = vars(module).get(explicit)
        if not (isinstance(cls, type) and issubclass(cls, Plugin) and cls is not Plugin):
            raise TypeError(
                f"插件 {name} 的 plugin.toml 里 class = {explicit!r} "
                f"不是 main.py 中可见的 Plugin 子类"
            )
        return cls

    candidates = [
        value
        for value in vars(module).values()
        if isinstance(value, type) and issubclass(value, Plugin) and value is not Plugin
    ]
    if not candidates:
        raise TypeError(f"插件 {name} 的 main.py 中未找到 Plugin 子类")
    own = [c for c in candidates if getattr(c, "__module__", None) == module.__name__]
    if own:
        candidates = own
    if len(candidates) > 1:
        log.warning(
            "插件 {} 中发现多个 Plugin 子类 {}，取 {}；"
            "建议在 plugin.toml 写 [plugin] class = \"...\" 明确指定",
            name, [c.__name__ for c in candidates], candidates[0].__name__,
        )
    return candidates[0]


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
