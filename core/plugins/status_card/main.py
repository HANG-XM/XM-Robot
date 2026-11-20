"""status_card 插件：/status 把框架运行状态画成一张图发出来。

数据采集（本文件）与绘制（render.py）刻意分离：render 只吃纯 dict，
可以脱离框架单测；本文件负责从 framework 门面把真实运行数据凑齐。

权限：命令声明为 admin 级 —— 当前权限模型里 admin 及以上只有
superusers 名单内的人能过（见 qqbot/plugin/permission.py），
即只有机器人主人在名单里才用得了，普通群成员发 /status 无响应。
"""

import ctypes
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from sqlmodel import func, select

from qqbot.logging import get_logger
from qqbot.plugin import Plugin, on_command
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

from .render import format_uptime, render

log = get_logger("plugin.status_card")


def _process_start_time() -> float:
    """本进程的启动时刻（Unix 秒）。

    Windows 用 kernel32.GetProcessTimes 拿真实的进程创建时间 ——
    插件可能在框架运行很久之后才首次加载，用「首次加载时间」当启动时间会
    把运行时长报成 0，属于说谎。取不到时返回 0，由调用方走 KV+PID 兜底。

    ★ 必须声明 argtypes/restype：不声明时 GetCurrentProcess 的伪句柄
    （-1）按 Python int 走默认转换会传丢，GetProcessTimes 报
    ERROR_INVALID_HANDLE(6)。这是本次实测踩到的坑。
    """
    try:
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        created, exit_t, kernel_t, user_t = (wintypes.FILETIME() for _ in range(4))
        ok = k32.GetProcessTimes(
            k32.GetCurrentProcess(),
            *[ctypes.byref(x) for x in (created, exit_t, kernel_t, user_t)],
        )
        if ok:
            stamp = (created.dwHighDateTime << 32) | created.dwLowDateTime
            return stamp / 1e7 - 11644473600.0  # FILETIME(1601) -> Unix
    except Exception:
        pass
    return 0.0


class StatusCardPlugin(Plugin):
    @on_command("status", aliases=["状态", "运行状态"], permission="admin")
    async def status(self, ctx) -> None:
        """/status：渲染状态卡并作为图片回复。"""
        data = self._collect(ctx)
        out = Path(self.plugin_dir) / "status_card.png"
        out.write_bytes(render(data))
        await ctx.reply_media(str(out), 1)

    # ---------- 数据采集 ----------

    def _uptime_seconds(self, ctx) -> float:
        """运行时长：优先进程创建时间；取不到时用 KV+PID 兜底（进程换代即重记）。"""
        start = _process_start_time()
        now = time.time()
        if start > 0 and start <= now:
            return now - start
        pid = os.getpid()
        saved = str(ctx.kv.get("boot_ts", "") or "")
        if saved.endswith(f"|{pid}"):
            try:
                return max(now - float(saved.rsplit("|", 1)[0]), 0.0)
            except ValueError:
                pass
        ctx.kv.set("boot_ts", f"{now}|{pid}")
        return 0.0

    def _message_stats(self) -> dict:
        """消息量统计（直接查库）。

        口径说明：今日/累计**不按 blocked 过滤** —— 老数据 blocked 是 NULL，
        `blocked == 0` 会把历史正常消息全漏掉；今日拦截单独按 `blocked == 1` 统计
        （NULL != 1，正好安全）。收/发按 direction 拆分。
        """
        midnight = int(
            datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        )
        m = storage_models.Message
        with storage_db.get_session() as s:
            total = s.exec(select(func.count(m.id))).one()
            today = s.exec(select(func.count(m.id)).where(m.timestamp >= midnight)).one()
            tin = s.exec(select(func.count(m.id)).where(m.direction == "in")).one()
            tout = s.exec(select(func.count(m.id)).where(m.direction == "out")).one()
            blocked_today = s.exec(
                select(func.count(m.id)).where(m.blocked == 1, m.timestamp >= midnight)
            ).one()
        return {
            "today": int(today),
            "total": int(total),
            "in": int(tin),
            "out": int(tout),
            "blocked_today": int(blocked_today),
        }

    def _collect(self, ctx) -> dict:
        """把状态卡需要的字段凑齐；任何单项失败都降级为缺省值并记日志，不炸整卡。"""
        fw = ctx.framework

        bot_name, bot_state = None, "not_configured"
        try:
            info = fw._get_bot_status()
            bot_name = info.get("bot_name")
            bot_state = info.get("bot") or "not_configured"
        except Exception as e:
            log.warning("读取 Bot 连接状态失败：{}", e)

        active, limit = 0, 0
        try:
            quota = fw.active_service.get_quota()
            active = sum(int(i.get("count", 0)) for i in quota.get("items", []))
            limit = int(quota.get("limit", 0))
        except Exception as e:
            log.warning("读取主动消息配额失败：{}", e)

        en, dis = 0, 0
        try:
            pm = getattr(fw, "plugin_manager", None)
            if pm is not None:
                en = len(pm.plugins)
                dis = len(pm.disabled_plugins())
        except Exception as e:
            log.warning("读取插件列表失败：{}", e)

        stats = {"today": 0, "total": 0, "in": 0, "out": 0, "blocked_today": 0}
        try:
            stats = self._message_stats()
        except Exception as e:
            log.warning("读取消息统计失败：{}", e)

        # 框架版本：与关于页同一权威（Electron 注入的环境变量）；Python 取主次版本号
        framework_version = os.environ.get("QQBOT_APP_VERSION", "").strip() or "unknown"
        python_version = f"{sys.version_info.major}.{sys.version_info.minor}"

        return {
            "bot_name": bot_name,
            "bot_state": bot_state,
            "uptime_seconds": self._uptime_seconds(ctx),
            "today_messages": stats["today"],
            "total_messages": stats["total"],
            "total_in": stats["in"],
            "total_out": stats["out"],
            "today_blocked": stats["blocked_today"],
            "today_active": active,
            "active_limit": limit,
            "plugins_enabled": en,
            "plugins_disabled": dis,
            "framework_version": framework_version,
            "python_version": python_version,
            "version": self.version or "0.1.0",
        }
