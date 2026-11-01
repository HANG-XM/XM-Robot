"""插件定时任务框架：TimerRegistry。

插件在 `on_load` 里经 `framework.timers` 注册定时任务；归属自动判定——
PluginManager 在调 `on_load` / `on_unload` 前后把当前插件名设到 registry 上
（try/finally 恢复，loader 是单事件循环顺序 await，窗口内无并发，实例属性足够）；
禁用 / 卸载 / 热重载时由 PluginManager 在调 `on_unload` **之前**整组摘除
（框架兜底，不指望插件在 on_unload 里自己清理）。

语义要点：
- 异常隔离：回调抛任何异常只记 ERROR 日志（带插件名与定时器名），循环不死。
- 不补跑：重启 / 重载后从当前时间重新计算下一次触发，不追补错过的次数。
- 同名重注册（热重载后 on_load 重跑）：先取消旧任务再注册新任务，不报错。
"""

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta

from qqbot.framework.errors import TimerError
from qqbot.logging import get_logger

log = get_logger("framework.scheduler")

# "HH:MM"：小时 1~2 位，分钟固定 2 位（"12:5" 不合法）
_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_hhmm(at: str) -> tuple[int, int]:
    """解析 "HH:MM" 为 (小时, 分钟)，非法抛 TimerError（如 "25:99"）。"""
    m = _HHMM_RE.match(str(at).strip())
    if m is None:
        raise TimerError(f"add_daily 的 at 必须是 HH:MM 格式，收到：{at!r}")
    hour, minute = int(m.group(1)), int(m.group(2))
    if hour > 23 or minute > 59:
        raise TimerError(f"add_daily 的 at 超出范围（0<=HH<=23，0<=MM<=59），收到：{at!r}")
    return hour, minute


def next_daily_run(hour: int, minute: int, now: datetime) -> datetime:
    """HH:MM 的下一次触发时刻（本地时间；now 参数供测试注入）。

    今天的时刻已过、或恰好等于当前时刻，都顺延到明天——恰好相等时若当场触发，
    循环会在同一分钟内反复重算、反复触发。
    """
    run_at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if run_at <= now:
        run_at += timedelta(days=1)
    return run_at


def seconds_until(hour: int, minute: int, now: datetime | None = None) -> float:
    """距下一次 HH:MM 的秒数（now 参数供测试注入）。"""
    if now is None:
        now = datetime.now()
    return (next_daily_run(hour, minute, now) - now).total_seconds()


class TimerRegistry:
    """插件定时任务注册表（每核心一个实例，挂在 framework.timers）。

    任务以 (插件名, 定时器名) 为键；插件手动 `cancel(name)` 依赖归属上下文，
    只是锦上添花——框架在禁用 / 卸载 / 热重载时必然兜底整组摘除。
    """

    def __init__(self) -> None:
        self._tasks: dict[tuple[str, str], asyncio.Task] = {}
        # 每个任务注册时的归属窗口号：区分「同一 on_load 内重名（bug，报错）」
        # 与「热重载后 on_load 重跑的同名重注册（先取消旧任务，不报错）」
        self._windows: dict[tuple[str, str], int] = {}
        # 注册规格 (kind, callback, args)：挂起 / 恢复定时器时按规格重建任务。
        # suspend 会把这些键移出本字典并放进快照，resume 再按快照放回。
        self._specs: dict[tuple[str, str], tuple[str, Callable[..., Awaitable[None]], tuple]] = {}
        self._current: str | None = None
        self._window_id: int = 0

    # ---------- 归属上下文（由 PluginManager 设置，插件不要碰） ----------

    def set_current_plugin(self, name: str | None) -> None:
        self._current = name
        if name is not None:
            self._window_id += 1  # 每次进入 on_load / on_unload 窗口都是新一代

    # ---------- 注册（插件在 on_load 里调用） ----------

    def add_timer(self, name: str, callback: Callable[[], Awaitable[None]], every: float) -> None:
        """每 every 秒触发一次 callback（无参 async 可调用；秒数支持小数）。"""
        if isinstance(every, bool) or not isinstance(every, (int, float)) or every <= 0:
            raise TimerError(f"add_timer 的 every 必须是正数（秒），收到：{every!r}")
        if not callable(callback):
            raise TimerError(f"add_timer 的 callback 必须是可调用对象，收到：{callback!r}")
        self._register(name, "every", callback, every)

    def add_daily(self, name: str, callback: Callable[[], Awaitable[None]], at: str) -> None:
        """每天固定 HH:MM 触发一次 callback。"""
        if not callable(callback):
            raise TimerError(f"add_daily 的 callback 必须是可调用对象，收到：{callback!r}")
        hour, minute = parse_hhmm(at)
        self._register(name, "daily", callback, hour, minute)

    def _register(self, name: str, kind: str, callback: Callable[[], Awaitable[None]], *args) -> None:
        owner = self._current
        if not owner:
            raise TimerError("定时器注册只能在插件 on_load 内进行（无法确定归属插件）")
        key = (owner, name)
        old = self._tasks.get(key)
        if old is not None:
            if self._windows.get(key) == self._window_id:
                # 同一 on_load 窗口内重名 = 插件代码 bug
                raise TimerError(f"定时器重名：插件 {owner!r} 已注册过 {name!r}")
            old.cancel()  # 跨窗口（热重载后 on_load 重跑）：先取消旧任务再注册新任务
        self._specs[key] = (kind, callback, args)
        self._windows[key] = self._window_id
        self._start(key, kind, callback, args)

    def _start(
        self, key: tuple[str, str], kind: str, callback: Callable[[], Awaitable[None]], args: tuple
    ) -> None:
        """按规格创建任务（注册与恢复共用）。"""
        runner = self._run_every if kind == "every" else self._run_daily
        self._tasks[key] = asyncio.create_task(
            runner(key, callback, *args), name=f"timer:{key[0]}:{key[1]}"
        )

    # ---------- 取消 ----------

    def cancel(self, name: str, plugin: str | None = None) -> None:
        """手动取消单个定时器。

        不传 plugin 时按归属上下文解析（on_load / on_unload 窗口内可用）；
        运行中（命令处理器、回调里）需显式传 `plugin=self.name`。
        """
        owner = plugin or self._current
        if not owner:
            log.warning("timers.cancel({}) 无法确定归属插件（上下文缺失），已忽略", name)
            return
        self._cancel_key((owner, name))

    def cancel_plugin(self, plugin_name: str) -> None:
        """整组摘除某插件的全部定时器（禁用 / 卸载 / 热重载时由框架兜底调用）。"""
        keys = {k for k in self._tasks if k[0] == plugin_name} | {
            k for k in self._specs if k[0] == plugin_name
        }
        for key in keys:
            self._cancel_key(key)

    def suspend(self, plugin_name: str) -> dict[tuple[str, str], tuple[str, Callable[..., Awaitable[None]], tuple]]:
        """挂起某插件的全部定时器：取消任务、保留注册规格，返回快照。

        用于热重载：先停掉旧实例的定时任务（避免与新实例同名定时器抢跑），
        但把规格留在快照里 —— 重载失败时可按 resume 原样恢复，不让定时任务静默死亡。
        快照里的规格同时从 _specs 移出，成功重载后直接丢弃快照即可（无需再 cancel）。
        """
        snapshot: dict[tuple[str, str], tuple[str, Callable[..., Awaitable[None]], tuple]] = {}
        for key in [k for k in self._specs if k[0] == plugin_name]:
            snapshot[key] = self._specs.pop(key)
        for key in [k for k in self._tasks if k[0] == plugin_name]:
            self._cancel_task(key)
        for key in [k for k in self._windows if k[0] == plugin_name]:
            self._windows.pop(key, None)
        return snapshot

    def resume(
        self, plugin_name: str, snapshot: dict[tuple[str, str], tuple[str, Callable[..., Awaitable[None]], tuple]]
    ) -> None:
        """按快照重建某插件的定时任务（只读快照，不依赖 _specs 残留）。

        同一 (插件, 定时器名) 若已有任务（例如新实例 on_load 已注册过），先取消再重建，
        保证落到旧实例的注册规格上，且不会留下两条同名任务。
        """
        for key, (kind, callback, args) in snapshot.items():
            if key[0] != plugin_name:
                continue
            self._cancel_task(key)
            self._specs[key] = (kind, callback, args)
            self._windows[key] = self._window_id
            self._start(key, kind, callback, args)

    def _cancel_key(self, key: tuple[str, str]) -> None:
        """彻底移除：任务、归属窗口与注册规格一并丢弃。"""
        self._specs.pop(key, None)
        self._cancel_task(key)

    def _cancel_task(self, key: tuple[str, str]) -> None:
        """只停任务（保留注册规格，供 suspend / resume 使用）。"""
        task = self._tasks.pop(key, None)
        self._windows.pop(key, None)
        if task is not None and not task.done():
            task.cancel()

    # ---------- 循环体 ----------

    async def _run_every(self, key: tuple[str, str], callback: Callable[[], Awaitable[None]], every: float) -> None:
        while True:
            await asyncio.sleep(every)
            await self._fire(key, callback)

    async def _run_daily(self, key: tuple[str, str], callback: Callable[[], Awaitable[None]], hour: int, minute: int) -> None:
        while True:
            # 每轮重算下一次触发：不补跑，停机 / 挂起错过的次数不追补
            await asyncio.sleep(seconds_until(hour, minute))
            await self._fire(key, callback)

    async def _fire(self, key: tuple[str, str], callback: Callable[[], Awaitable[None]]) -> None:
        owner, name = key
        try:
            await callback()
        except asyncio.CancelledError:
            raise
        except Exception:
            # 异常隔离：只记日志，循环不死
            log.error("定时器回调异常（插件：{}，定时器：{}）", owner, name, exc_info=True)
