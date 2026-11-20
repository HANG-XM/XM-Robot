"""关于页版本来源：环境变量注入优先，botpy 版本读包内常量。

0.3.22 之前的写法是 `importlib.metadata.version("qqbot-core")` / `("qq-botpy-v2")`，
打包成 PyInstaller onedir 后 `_internal/` 里只有第三方库的 dist-info，这两个包
**没有** —— 正式包里关于页永远是 unknown。这里钉住替换后的三条来源：

1. 环境变量（Electron 主进程注入 app.getVersion()）→ 最高优先
2. 未注入时回退包元数据（源码运行 / 开发机才走得到）
3. botpy 走 `botpy.__version__`，读不到才回退包元数据
"""

import asyncio
import time
from types import SimpleNamespace

import botpy

from qqbot.api import routes_about


def _request():
    return SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(bot_status_provider=None, started_at=time.time())
        )
    )


def _about() -> dict:
    return asyncio.run(routes_about.about(_request()))


def test_about_endpoint_counts_plugins_with_real_manager_shape():
    """端点级：plugin_manager 的形状必须与真实 PluginManager 一致。

    0.3.27 事故：`disabled_plugins` 在 manager 上是**方法**（返回 set 快照），
    实现方当属性用了 —— 旧测试的 pm 是 None（走不到这段）或 stub 给裸 set，
    测试全绿、真机关于页 500。此测试钉住「方法 + 计数正确」两条。
    """
    from pathlib import Path

    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                bot_status_provider=lambda: {"bot_name": "小梦"},
                plugin_manager=SimpleNamespace(
                    plugins={"a": object(), "b": object()},
                    disabled_plugins=lambda: {"c"},  # 与真实形状对齐：可调用
                    plugins_dir=Path("."),
                ),
                started_at=time.time(),
            )
        )
    )
    r = asyncio.run(routes_about.about(request))
    assert r["plugin_count"] == 2
    assert r["plugin_disabled"] == 1
    assert r["sdk_bot_name"] == "小梦"


def test_injected_version_wins(monkeypatch):
    monkeypatch.setenv(routes_about.APP_VERSION_ENV, "9.9.9")
    r = _about()
    assert r["framework_version"] == "9.9.9"
    assert r["core_version"] == "9.9.9", "框架与核心同步发版，必须是同一个值"


def test_injected_version_is_stripped(monkeypatch):
    """环境变量带空白时不该把空白带进界面（显示成 ' 0.3.22 '）。"""
    monkeypatch.setenv(routes_about.APP_VERSION_ENV, "  0.3.22  ")
    assert _about()["core_version"] == "0.3.22"


def test_botpy_version_comes_from_module(monkeypatch):
    """botpy 版本读包内 `__version__`：它随字节码一起打包，正式包里也读得到。"""
    assert _about()["botpy_version"] == botpy.__version__


def test_botpy_version_falls_back_to_metadata(monkeypatch):
    """包内常量缺失时才查元数据 —— 用 monkeypatch 去掉属性模拟老版本 botpy。"""
    monkeypatch.delattr(botpy, "__version__", raising=False)
    monkeypatch.setattr(
        routes_about, "_pkg_version", lambda name: f"meta:{name}"
    )
    assert _about()["botpy_version"] == "meta:qq-botpy-v2"


def test_falls_back_to_metadata_when_env_absent(monkeypatch):
    monkeypatch.delenv(routes_about.APP_VERSION_ENV, raising=False)
    monkeypatch.setattr(routes_about, "_pkg_version", lambda name: f"meta:{name}")
    r = _about()
    assert r["framework_version"] == "meta:qqbot-core"
    assert r["core_version"] == "meta:qqbot-core"
