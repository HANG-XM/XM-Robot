"""审计日志：敏感操作落库（audit_logs 表），写库失败绝不影响主操作。

口径与 `MessageSender._record_sent` 一致：只在成功出口调用；本模块的
`record` 自身再兜一层底 —— 任何异常只 log.warning，永不 raise。
"""

import json

from qqbot.logging import get_logger
from qqbot.storage import db as storage_db
from qqbot.storage import models

log = get_logger("framework.audit")


async def record(
    action: str,
    scene: str | None = None,
    target_id: str | None = None,
    detail: dict | None = None,
) -> None:
    """记录一条审计日志（永不 raise）。

    detail 序列化为 JSON 文本存入（detail 为 None 存空串）。
    写库失败只记 warning —— 审计是旁路，绝不能让主操作跟着失败。
    """
    try:
        await _write(action, scene, target_id, detail)
    except Exception:
        log.warning("审计日志写入失败（不影响主操作）：action={}", action, exc_info=True)


async def _write(
    action: str,
    scene: str | None,
    target_id: str | None,
    detail: dict | None,
) -> None:
    """实际写库（可被测试注入失败点）。"""
    text = json.dumps(detail, ensure_ascii=False) if detail is not None else ""
    with storage_db.get_session() as session:
        session.add(
            models.AuditLog(action=action, scene=scene, target_id=target_id, detail=text)
        )
        session.commit()
