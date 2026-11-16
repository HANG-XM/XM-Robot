"""审计日志：敏感操作落库（audit_logs 表），写库失败绝不影响主操作。

口径：**成功与失败都记**。成功由各业务出口调用（此时不传 error）；
失败由路由/服务层在返回错误前调用并带上 error —— 否则「操作失败了」
这件事在操作记录页完全看不到（0.3.25 前就是这个状态）。
本模块的 `record` 自身再兜一层底 —— 任何异常只 log.warning，永不 raise。
"""

import json

from qqbot.logging import get_logger
from qqbot.storage import db as storage_db
from qqbot.storage import models

log = get_logger("framework.audit")

# 失败原因落库上限：异常 repr 可能带整段请求体/堆栈片段，截断避免把表撑大
_ERROR_MAX = 2000


async def record(
    action: str,
    scene: str | None = None,
    target_id: str | None = None,
    detail: dict | None = None,
    error: str | None = None,
) -> None:
    """记录一条审计日志（永不 raise）。

    detail 序列化为 JSON 文本存入（detail 为 None 存空串）。
    error 为 None 表示操作成功；非 None 是失败原因（自动截断到 _ERROR_MAX）。
    写库失败只记 warning —— 审计是旁路，绝不能让主操作跟着失败。
    """
    try:
        await _write(action, scene, target_id, detail, error)
    except Exception:
        log.warning("审计日志写入失败（不影响主操作）：action={}", action, exc_info=True)


async def _write(
    action: str,
    scene: str | None,
    target_id: str | None,
    detail: dict | None,
    error: str | None = None,
) -> None:
    """实际写库（可被测试注入失败点）。"""
    text = json.dumps(detail, ensure_ascii=False) if detail is not None else ""
    reason = str(error)[:_ERROR_MAX] if error else None
    with storage_db.get_session() as session:
        session.add(
            models.AuditLog(
                action=action, scene=scene, target_id=target_id, detail=text, error=reason
            )
        )
        session.commit()
