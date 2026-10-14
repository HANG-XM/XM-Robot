"""插件管理器：目录扫描、启停、热重载。

- load_all()：扫描 plugins_dir 下的插件目录并加载
- watchfiles 监听目录变化，自动 reload 对应插件（开发模式）
- 单个插件加载/运行异常仅记录日志，不影响主进程与其他插件
"""

import asyncio
from contextlib import suppress
from pathlib import Path
from typing import Any

from watchfiles import awatch

from qqbot.command.registry import CommandRegistry
from qqbot.logging import get_logger
from qqbot.plugin import Plugin
from qqbot.plugin.loader import load_plugin, unload_module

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
        try:
            plugin = load_plugin(plugin_dir, self.framework, self.command_registry)
            self.plugins[plugin.name] = plugin
            self._enabled.setdefault(plugin.name, True)
            await plugin.on_load(self.framework)
            return plugin
        except Exception:
            # 插件异常不崩溃主进程
            log.exception("插件加载失败：{}（已跳过，不影响其他插件）", plugin_dir.name)
            return None

    async def unload_all(self) -> None:
        """卸载全部插件（核心退出时调用）。"""
        for name, plugin in list(self.plugins.items()):
            with suppress(Exception):
                await plugin.on_unload()
            self.command_registry.unregister_plugin(name)
            unload_module(name)
        self.plugins.clear()
        self._enabled.clear()

    # ---------- 启停 ----------

    def is_enabled(self, name: str) -> bool:
        return self._enabled.get(name, False)

    def enable(self, name: str) -> None:
        self._require_plugin(name)
        self._enabled[name] = True
        log.info("插件已启用：{}", name)

    def disable(self, name: str) -> None:
        self._require_plugin(name)
        self._enabled[name] = False
        log.info("插件已禁用：{}", name)

    async def reload(self, name: str) -> None:
        """热重载：卸载旧实例（含命令与模块）后重新加载，保留启停状态。"""
        self._require_plugin(name)
        enabled = self._enabled.get(name, True)
        old = self.plugins.pop(name)
        try:
            await old.on_unload()
        except Exception:
            log.exception("插件卸载钩子异常：{}", name)
        self.command_registry.unregister_plugin(name)
        unload_module(name)

        plugin_dir = self.plugins_dir / name
        # 加载失败时插件处于缺失状态，需重新 load_all 或再次 reload
        plugin = await self._load_one(plugin_dir)
        if plugin is not None:
            self._enabled[plugin.name] = enabled
            log.info("插件重载完成：{}", name)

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
                names = self._changed_plugin_names(changes)
                for name in sorted(names):
                    if name not in self.plugins:
                        continue
                    try:
                        await self.reload(name)
                    except Exception as e:
                        log.exception("插件热重载失败：{}", name)
                        await self._notify("plugin_reload_failed", "插件重载失败", f"{name}: {e!r}")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("插件目录监听异常退出")

    async def _notify(self, kind: str, title: str, detail: str) -> None:
        """发布关键事件通知（经 framework.bus，供 Electron 弹 Windows 通知）。"""
        bus = getattr(self.framework, "bus", None)
        if bus is None:
            return
        with suppress(Exception):
            await bus.publish("notify", {"kind": kind, "title": title, "detail": detail})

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
