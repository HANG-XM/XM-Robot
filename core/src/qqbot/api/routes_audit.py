"""审计日志查询路由：GET /api/audit（分页 + action 精确过滤）。"""

import json

from fastapi import APIRouter, Depends
from sqlmodel import func, select

from qqbot.api import auth
from qqbot.storage import db as storage_db
from qqbot.storage import models

router = APIRouter(dependencies=[Depends(auth.verify_token)])


@router.get("/api/audit")
async def list_audit(
    page: int = 1,
    page_size: int = 50,
    action: str | None = None,
    only_failed: bool = False,
) -> dict:
    """审计日志分页查询：created_at desc, id desc；action 精确匹配。

    only_failed=True 只返回失败记录（error 非空）—— 失败排错时不必翻几百条成功。
    """
    page = max(1, page)
    page_size = min(max(1, page_size), 200)
    with storage_db.get_session() as session:
        base = select(models.AuditLog)
        if action:
            base = base.where(models.AuditLog.action == action)
        if only_failed:
            base = base.where(models.AuditLog.error.is_not(None))
        total = session.exec(select(func.count()).select_from(base.subquery())).one()
        rows = session.exec(
            base.order_by(models.AuditLog.created_at.desc(), models.AuditLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
    items = []
    for r in rows:
        # detail 是 JSON 文本；解析失败（历史脏数据）原样返回字符串
        try:
            detail = json.loads(r.detail) if r.detail else None
        except (json.JSONDecodeError, TypeError):
            detail = r.detail
        items.append(
            {
                "id": r.id,
                "action": r.action,
                "scene": r.scene,
                "target_id": r.target_id,
                "detail": detail,
                # None = 成功；非空是失败原因（老库补列后这批全是 None，语义正好）
                "error": r.error,
                "created_at": r.created_at,
            }
        )
    return {"total": total, "page": page, "page_size": page_size, "items": items}
