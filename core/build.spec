# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置：Python 核心 -> dist/qqbot-core/（onedir）。

要点：
- onedir 模式：bootloader 与 Python 运行时分离，taskkill /T 可完整杀死进程树；
  onefile 下 kill 父进程会遗留持有 QQ 网关连接的 Python 子进程（僵尸双进程根因）。
- console=True：保留 stdout，Electron 主进程需读取第一行握手 JSON。
- hiddenimports 显式列出动态加载的模块，缺失会在运行时 ImportError。
- 不打入 config 模板：运行时代码只读用户目录的 config/config.toml，
  config/config.default.toml 仅供手动复制参考，不进包。
"""

a = Analysis(
    ["src/qqbot/__main__.py"],
    pathex=["src"],
    binaries=[],
    datas=[],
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
        # 插件目录不在静态分析范围内：插件代码里的 import 不会被打进来，
        # 用到 Pillow（status_card 画状态卡）这类库必须在这里点名。
        "PIL",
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
    [],
    exclude_binaries=True,
    name="qqbot-core",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="qqbot-core",
)
