"""关于信息路由：框架/核心/Python/botpy 版本与运行时长。"""

import importlib.metadata
import os
import platform
import time

import botpy
from fastapi import APIRouter, Depends, Request

from qqbot.api import auth

router = APIRouter(dependencies=[Depends(auth.verify_token)])

# 仓库地址，未配置时为 None，前端将禁用"项目主页"按钮
REPO_URL = None

# 版本注入变量：Electron 主进程 spawn 核心时写入 app.getVersion()
APP_VERSION_ENV = "QQBOT_APP_VERSION"


def _pkg_version(dist_name: str) -> str:
    """读取已安装包的版本；未安装时返回 unknown。"""
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def _app_version() -> str:
    """应用版本（框架与核心同步发版，同一个值）。

    为什么先读环境变量：打包成 PyInstaller onedir 之后，`_internal/` 里只有
    第三方库的 dist-info，**没有 qqbot-core 自己的** —— `importlib.metadata`
    在正式包里永远拿不到版本，关于页显示 unknown 就是这么来的（0.3.22 前）。
    版本权威只有 electron/package.json 一处，由主进程启动核心时注入环境变量；
    这里刻意不再写一份 Python 侧常量，否则又会变成两处定义。
    """
    injected = os.environ.get(APP_VERSION_ENV, "").strip()
    if injected:
        return injected
    return _pkg_version("qqbot-core")


def _botpy_version() -> str:
    """botpy 版本：包内 `__version__` 优先。

    同上，qq-botpy-v2 的 dist-info 也没进包，但 `botpy.__version__` 是模块级
    常量，PyInstaller 把它连同字节码一起打包，正式包里读得到（实测 1.0.2）。
    """
    version = getattr(botpy, "__version__", None)
    if version:
        return str(version)
    return _pkg_version("qq-botpy-v2")


@router.get("/api/about")
async def about(request: Request) -> dict:
    """关于信息：版本、环境、运行时长、插件与数据概况。"""
    bot_name: str | None = None
    provider = request.app.state.bot_status_provider
    if provider is not None:
        bot_name = provider().get("bot_name")
    version = _app_version()

    # 插件概况：加载成功（含禁用中的实例）与禁用名单分别计。
    # disabled_plugins 是方法（返回 set 快照），不是属性 —— 0.3.27 当属性
    # 用直接把关于页炸成 500，教训：stub 要长得和真的一样，不是长得能过。
    pm = getattr(request.app.state, "plugin_manager", None)
    plugin_count = len(pm.plugins) if pm is not None else 0
    plugin_disabled = len(pm.disabled_plugins()) if pm is not None else 0
    plugins_dir = str(pm.plugins_dir) if pm is not None else None

    # 数据库：文件大小（不存在时为 0）
    settings = getattr(request.app.state, "settings", None)
    db_path = getattr(settings, "db_path", None) if settings is not None else None
    db_size = 0
    if db_path:
        try:
            db_size = os.path.getsize(db_path)
        except OSError:
            db_size = 0

    started_at = request.app.state.started_at
    return {
        "framework_version": version,
        "core_version": version,
        "python_version": platform.python_version(),
        "python_impl": platform.python_implementation(),
        "os_info": f"{platform.system()} {platform.release()}",
        "botpy_version": _botpy_version(),
        "sdk_bot_name": bot_name,
        "started_at": started_at,
        "uptime": time.time() - started_at,
        "pid": os.getpid(),
        "plugin_count": plugin_count,
        "plugin_disabled": plugin_disabled,
        "plugins_dir": plugins_dir,
        "db_path": db_path,
        "db_size": db_size,
        "repo_url": REPO_URL,
    }
