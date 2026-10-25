"""插件管理器：目录扫描、启停、热重载。

- load_all()：扫描 plugins_dir 下的插件目录并加载
- watchfiles 监听目录变化，自动 reload 对应插件（开发模式）
- 单个插件加载/运行异常仅记录日志，不影响主进程与其他插件
"""

import asyncio
import json
import sys
from collections import defaultdict
from contextlib import suppress
from pathlib import Path
from typing import Any

from sqlmodel import select
from watchfiles import awatch

from qqbot.command.registry import CommandRegistry
from qqbot.framework.notify import publish_notify
from qqbot.logging import get_logger
from qqbot.plugin import Plugin
from qqbot.plugin.loader import (
    EventHandler,
    _register_commands,
    collect_event_handlers,
    load_plugin,
    unload_module,
)
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

log = get_logger("plugin.manager")

# 触发重载的文件类型
_WATCH_SUFFIXES = (".py", ".toml")


class PluginManager:
    """插件管理器。"""

    def __init__(self, plugins_dir: str, framework: Any = None, watch_plugins: bool = True) -> None:
        self.plugins_dir = Path(plugins_dir).resolve()
        # framework 由 app 组装完成后反注（加载插件时才使用）
        self.framework = framework
        self.command_registry = CommandRegistry()
        self.plugins: dict[str, Plugin] = {}
        self._enabled: dict[str, bool] = {}
        # 事件名 -> 订阅了该事件的处理器（由 loader 扫描 @on_event 得到）
        self._event_handlers: dict[str, list[EventHandler]] = defaultdict(list)
        # 插件名 -> 它注册的全部事件处理器（卸载/重载时整组摘掉）
        self._plugin_events: dict[str, list[EventHandler]] = defaultdict(list)
        # 插件名 -> 实际目录（目录名可与 plugin.toml 的 name 不同）
        self.plugin_dirs: dict[str, Path] = {}
        # 插件名 -> plugin.toml [config] 默认值（KV 合并前的基线）
        self._config_defaults: dict[str, dict] = {}
        self._watch_task: asyncio.Task | None = None
        self._watch_enabled = watch_plugins

    # ---------- 加载 ----------

    async def load_all(self) -> None:
        """扫描插件目录，加载全部插件。"""
        if not self.plugins_dir.is_dir():
            log.warning("插件目录不存在，跳过加载：{}", self.plugins_dir)
            return
        for child in sorted(self.plugins_dir.iterdir()):
            if child.is_dir() and (child / "plugin.toml").is_file():
                await self._load_one(child)

    async def _load_one(self, plugin_dir: Path) -> Plugin | None:
        # a. 加载（读 toml / 导入模块 / 注册命令）
        try:
            plugin = load_plugin(plugin_dir, self.framework, self.command_registry)
        except Exception:
            # 插件异常不崩溃主进程
            log.exception("插件加载失败：{}（已跳过，不影响其他插件）", plugin_dir.name)
            return None

        # b. 合并配置（KV 覆盖 toml 默认）——必须在 on_load 之前，插件 on_load 里要读 self.config
        self._config_defaults[plugin.name] = dict(plugin.config or {})
        self._apply_kv_config(plugin)

        # c. on_load 失败：把刚注册的命令与模块全部摘掉，不留在插件列表里
        try:
            await plugin.on_load(self.framework)
        except Exception:
            self._config_defaults.pop(plugin.name, None)
            self.command_registry.unregister_plugin(plugin.name)
            unload_module(plugin.name)
            log.exception("插件 on_load 失败：{}（已回滚，不影响其他插件）", plugin_dir.name)
            return None

        self.plugins[plugin.name] = plugin
        self.plugin_dirs[plugin.name] = plugin_dir
        self._enabled.setdefault(plugin.name, True)
        self._bind_events(plugin)
        return plugin

    async def unload_all(self) -> None:
        """卸载全部插件（核心退出时调用）。"""
        for name, plugin in list(self.plugins.items()):
            with suppress(Exception):
                await plugin.on_unload()
            self.command_registry.unregister_plugin(name)
            self.unbind_events(name)
            unload_module(name)
        self.plugins.clear()
        self._enabled.clear()
        self.plugin_dirs.clear()
        self._config_defaults.clear()

    # ---------- 事件订阅 ----------

    def _bind_events(self, plugin: Plugin) -> None:
        """把插件声明的事件处理器登记到事件表。"""
        self.unbind_events(plugin.name)
        handlers = collect_event_handlers(plugin, plugin.name)
        if not handlers:
            return
        self._plugin_events[plugin.name] = handlers
        for h in handlers:
            self._event_handlers[h.event].append(h)

    def unbind_events(self, name: str) -> None:
        """摘掉某个插件的全部事件订阅（卸载 / 重载前调用）。"""
        for h in self._plugin_events.pop(name, []):
            bucket = self._event_handlers.get(h.event)
            if not bucket:
                continue
            self._event_handlers[h.event] = [
                x for x in bucket if not (x.plugin_name == h.plugin_name and x.handler == h.handler)
            ]
            if not self._event_handlers[h.event]:
                self._event_handlers.pop(h.event, None)

    def find_event_handlers(self, event_type: str) -> list[EventHandler]:
        """返回订阅了该事件的处理器（调用方负责判断插件是否启用）。"""
        return list(self._event_handlers.get(event_type, ()))

    # ---------- 配置（KV 覆盖 toml 默认） ----------

    def _apply_kv_config(self, plugin: Plugin) -> None:
        """把 KVStore("plugin_config:" + name) 的配置合并进 plugin.config。

        plugin.toml 的 [config] 作为默认值，KV 覆盖优先；KV 读取失败保留默认值。
        """
        defaults = self._config_defaults.get(plugin.name) or {}
        try:
            with storage_db.get_session() as session:
                rows = session.exec(
                    select(storage_models.KVStore).where(
                        storage_models.KVStore.namespace == f"plugin_config:{plugin.name}"
                    )
                ).all()
        except Exception:
            log.warning("读取插件 KV 配置失败（保留 toml 默认）：{}", plugin.name, exc_info=True)
            plugin.config = dict(defaults)
            return
        merged = dict(defaults)
        for row in rows:
            try:
                value = json.loads(row.value)
            except (json.JSONDecodeError, TypeError):
                value = row.value
            if row.key == "config" and isinstance(value, dict):
                merged.update(value)
            else:
                merged[row.key] = value
        plugin.config = merged

    def refresh_plugin_config(self, name: str) -> None:
        """配置保存后重新合并 KV 到运行中的插件实例（无需重载插件）。"""
        plugin = self.plugins.get(name)
        if plugin is not None:
            self._apply_kv_config(plugin)

    # ---------- 启停 ----------

    def is_enabled(self, name: str) -> bool:
        return self._enabled.get(name, False)

    async def enable(self, name: str) -> dict:
        """启用：恢复生命周期（on_load + 重挂命令/事件）。

        禁用只是暂停、实例保留在 plugins 里，所以启用要走一遍完整 on_load ——
        插件在 on_load 里建立的总线订阅（bus.subscribe）随禁用时的 on_unload
        摘掉了，必须重新建立。返回 {"ok": bool, "error": str|None}。
        """
        self._require_plugin(name)
        if self._enabled.get(name, False):
            return {"ok": True}
        plugin = self.plugins[name]
        try:
            await plugin.on_load(self.framework)
        except Exception as e:
            # on_load 失败：插件实际没起来，保持禁用并回滚本次可能的部分注册
            self.command_registry.unregister_plugin(name)
            self.unbind_events(name)
            log.exception("插件启用失败（on_load 异常，保持禁用）：{}", name)
            return {"ok": False, "error": repr(e)}
        self._enabled[name] = True
        self._bind_events(plugin)
        _register_commands(plugin, plugin.name, self.command_registry)
        log.info("插件已启用：{}", name)
        return {"ok": True}

    async def disable(self, name: str) -> dict:
        """禁用：暂停生命周期（on_unload + 摘命令/事件钩子），实例保留。

        关键是 on_unload：插件自己经 bus.subscribe 建立的订阅只能由插件在
        on_unload 里摘除（框架无法代摘）—— 只翻 enabled 布尔挡不住总线通路，
        dispatcher 的 enabled 检查只覆盖命令与事件钩子两条路。
        """
        self._require_plugin(name)
        if not self._enabled.get(name, False):
            return {"ok": True}
        plugin = self.plugins[name]
        self.command_registry.unregister_plugin(name)
        self.unbind_events(name)
        try:
            await plugin.on_unload()
        except Exception:
            log.exception("插件禁用时 on_unload 异常（命令与事件已摘除）：{}", name)
        self._enabled[name] = False
        log.info("插件已禁用：{}", name)
        return {"ok": True}

    async def reload(self, name: str) -> dict:
        """热重载：先加载新实例到临时变量，成功才替换，失败保留旧实例。

        返回 {"ok": bool, "error": str|None}。目录名可与插件名不同（按
        self.plugin_dirs 记录的真实目录加载）；重载后插件改名则以新名保留。
        """
        self._require_plugin(name)
        plugin_dir = self.plugin_dirs.get(name)
        if plugin_dir is None or not plugin_dir.is_dir():
            return {"ok": False, "error": f"插件目录不存在：{plugin_dir}"}
        old = self.plugins[name]
        enabled = self._enabled.get(name, True)
        # 先注销旧插件占用的全部命令与事件：load_plugin 内部会注册新命令，
        # 同名重载时旧插件独有、新插件没有的命令会残留且指向已卸载的旧实例
        self.command_registry.unregister_plugin(name)
        self.unbind_events(name)
        # 快照现有插件模块，供失败时完整回滚
        before_modules = {
            k: v for k, v in sys.modules.items() if k.startswith("qqbot_plugin_")
        }

        # a. 先尝试加载新插件到临时变量（加载异常时回滚模块并恢复旧命令/事件，保留旧实例）
        try:
            new_plugin = load_plugin(plugin_dir, self.framework, self.command_registry)
        except Exception as e:
            self._restore_modules(before_modules)
            _register_commands(old, name, self.command_registry)
            self._bind_events(old)
            log.exception("插件重载失败（已保留旧实例）：{}", name)
            return {"ok": False, "error": repr(e)}

        new_name = new_plugin.name
        self._config_defaults[new_name] = dict(new_plugin.config or {})
        self._apply_kv_config(new_plugin)

        # b. on_load 失败：注销新命令/事件、恢复旧命令与旧模块，保留旧实例
        try:
            await new_plugin.on_load(self.framework)
        except Exception as e:
            self.command_registry.unregister_plugin(new_name)
            self._restore_modules(before_modules)
            _register_commands(old, name, self.command_registry)
            self._bind_events(old)
            log.exception("插件 on_load 失败（已回滚保留旧实例）：{}", name)
            return {"ok": False, "error": repr(e)}

        # c. 加载成功：卸载旧实例并替换
        try:
            await old.on_unload()
        except Exception:
            log.exception("插件卸载钩子异常：{}", name)
        if new_name != name:
            self.command_registry.unregister_plugin(name)
            self.unbind_events(name)
            unload_module(name)
            self.plugins.pop(name, None)
            self.plugin_dirs.pop(name, None)
            self._enabled.pop(name, None)
            self._config_defaults.pop(name, None)
        self.plugins[new_name] = new_plugin
        self.plugin_dirs[new_name] = plugin_dir
        self._enabled[new_name] = enabled
        self._bind_events(new_plugin)
        if not enabled:
            # 与 disable 同语义：重载会重跑 on_load（总线订阅等随之复活），
            # 禁用状态下必须再次停掉生命周期，否则「已禁用」插件继续收消息
            self.command_registry.unregister_plugin(new_name)
            self.unbind_events(new_name)
            with suppress(Exception):
                await new_plugin.on_unload()
        log.info("插件重载完成：{}（目录：{}）", new_name, plugin_dir.name)
        return {"ok": True}

    @staticmethod
    def _restore_modules(before_modules: dict[str, Any]) -> None:
        """把 sys.modules 中的插件模块恢复到快照状态（移除新增、还原被覆盖、补回被清）。"""
        for key in [k for k in list(sys.modules) if k.startswith("qqbot_plugin_")]:
            if key in before_modules:
                if sys.modules[key] is not before_modules[key]:
                    sys.modules[key] = before_modules[key]
            else:
                sys.modules.pop(key, None)
        # 上面只遍历「当前存在」的键；加载前被清掉的旧子模块已经不在 sys.modules 里，
        # 遍历不到 —— 必须显式补回，否则回滚后 sys.modules 与活着的旧实例不一致
        # （插件函数体内的相对导入会静默绑到「加载失败的新代码」上）。
        for key, mod in before_modules.items():
            sys.modules.setdefault(key, mod)

    def _require_plugin(self, name: str) -> Plugin:
        plugin = self.plugins.get(name)
        if plugin is None:
            raise KeyError(f"插件不存在：{name}")
        return plugin

    # ---------- 元数据 ----------

    def list_plugins(self) -> list[dict]:
        """插件元数据列表（供 API 与管理界面）。"""
        return [
            {
                "name": p.name,
                "version": p.version,
                "description": p.description,
                "enabled": self._enabled.get(p.name, False),
                "permissions": p.permissions,
                "commands": p.commands,
                "events": getattr(p, "events", []),
            }
            for p in self.plugins.values()
        ]

    # ---------- 热重载监听 ----------

    async def start_watching(self) -> None:
        """启动目录监听（watch_plugins=true 时插件文件变化自动 reload）。"""
        if not self._watch_enabled:
            log.info("插件热重载监听已禁用（watch_plugins=false）")
            return
        if self._watch_task is not None or not self.plugins_dir.is_dir():
            return
        self._watch_task = asyncio.create_task(self._watch_loop(), name="plugin-watcher")
        log.info("插件目录热重载监听已启动：{}", self.plugins_dir)

    async def stop_watching(self) -> None:
        if self._watch_task is None:
            return
        self._watch_task.cancel()
        with suppress(asyncio.CancelledError):
            await self._watch_task
        self._watch_task = None

    async def _watch_loop(self) -> None:
        try:
            async for changes in awatch(self.plugins_dir, debounce=500, recursive=True):
                dir_names = self._changed_plugin_names(changes)
                for dir_name in sorted(dir_names):
                    # 目录名 -> 插件名（目录名可与 plugin.toml 的 name 不同）
                    name = next(
                        (n for n, d in self.plugin_dirs.items() if d.name == dir_name),
                        None,
                    )
                    if name is None:
                        continue
                    try:
                        result = await self.reload(name)
                        if not result.get("ok"):
                            log.error("插件热重载失败：{}：{}", name, result.get("error"))
                            await self._notify(
                                "plugin_reload_failed", "插件重载失败",
                                f"{name}: {result.get('error')}",
                            )
                    except Exception as e:
                        log.exception("插件热重载失败：{}", name)
                        await self._notify("plugin_reload_failed", "插件重载失败", f"{name}: {e!r}")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("插件目录监听异常退出")

    async def _notify(self, kind: str, title: str, detail: str) -> None:
        """发布关键事件通知（经 framework.bus，供 Electron 分级提示）。"""
        await publish_notify(getattr(self.framework, "bus", None), kind, title, detail)

    def _changed_plugin_names(self, changes) -> set[str]:
        """从 watchfiles 变更集合提取受影响的插件目录名。"""
        names: set[str] = set()
        for _, path_str in changes:
            path = Path(path_str)
            if path.suffix not in _WATCH_SUFFIXES:
                continue
            try:
                rel = path.relative_to(self.plugins_dir)
            except ValueError:
                continue
            if len(rel.parts) >= 2:
                names.add(rel.parts[0])
        return names
