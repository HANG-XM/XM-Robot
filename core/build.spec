# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Python 核心 -> qqbot-core.exe（onefile）。

要点：
- console=True：保留 stdout，Electron 主进程需读取第一行握手 JSON。
- hiddenimports 显式列出动态加载的模块，缺失会在运行时 ImportError。
- datas 打入 config 默认模板（不含密钥；真实 config.toml 由引导页在用户目录生成）。
"""

a = Analysis(
    ["src/qqbot/__main__.py"],
    pathex=["src"],
    binaries=[],
    datas=[("config/config.default.toml", "config")],
    hiddenimports=[
        # uvicorn 按字符串动态导入的子模块
        "uvicorn.logging",
        "uvicorn.loops.auto",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan.on",
        # botpy（qq-botpy-v2）
        "botpy",
        "botpy.api",
        "botpy.message",
        # ORM
        "sqlmodel",
        # APScheduler 按需加载的触发器/执行器（date 供 reminder 插件一次性任务使用）
        "apscheduler.triggers.interval",
        "apscheduler.triggers.date",
        "apscheduler.executors.asyncio",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="qqbot-core",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)
