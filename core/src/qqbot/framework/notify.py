"""关键事件通知：载荷契约与分级的**唯一**定义处。

载荷契约（必须与 electron 侧对齐，勿单方面修改）：
    {"level": "critical" | "warn" | "info", "kind": str, "title": str, "detail": str}

level 决定 electron 侧行为（electron/main.js:393 `notify()`）：
    critical → 弹 Windows 系统通知（同类 5 分钟去重）+ 转发渲染层
    warn/info → 仅转发渲染层，由界面内提示承载

对应的渲染层消费者：electron/renderer/src/components/NotifyBridge.vue
"""

from contextlib import suppress
from typing import Any

# kind → level。新增 kind 时必须在这里登记，否则回落到 DEFAULT_LEVEL。
LEVEL_BY_KIND: dict[str, str] = {
    # 额度耗尽需要用户处理（当天不再发送），值得弹系统通知
    "quota_exhausted": "critical",
    # 平台拒绝、插件异常、重载失败都属于「注意但不打断」
    "active_forbidden": "warn",
    "plugin_error": "warn",
    "plugin_reload_failed": "warn",
}

DEFAULT_LEVEL = "warn"


def level_for(kind: str) -> str:
    """按 kind 取分级；未知 kind 回落到 DEFAULT_LEVEL（不抛异常）。"""
    return LEVEL_BY_KIND.get(kind, DEFAULT_LEVEL)


async def publish_notify(bus: Any, kind: str, title: str, detail: str) -> None:
    """发布一条关键事件通知。bus 为空或发布失败一律静默 —— 通知失败不能影响主流程。"""
    if bus is None:
        return
    payload = {"level": level_for(kind), "kind": kind, "title": title, "detail": detail}
    with suppress(Exception):
        await bus.publish("notify", payload)
