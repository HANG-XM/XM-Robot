"""存储清理路由：消息记录 / 日志文件 / 业务数据。"""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlmodel import delete

from qqbot.api import auth
from qqbot.framework import audit
from qqbot.logging import get_logger
from qqbot.storage import db as storage_db
from qqbot.storage import models

log = get_logger("api.storage")

router = APIRouter(dependencies=[Depends(auth.verify_token)])

_LOG_DIR = Path("data/logs")

# database 清理覆盖的业务表（保留表结构）
_BUSINESS_TABLES = ("messages", "users", "groups", "kv_store", "active_msg_counter", "audit_logs")


class CleanupBody(BaseModel):
    type: str  # messages / logs / database
    confirm: bool = False


@router.post("/api/storage/cleanup")
async def storage_cleanup(body: CleanupBody) -> dict:
    """按类型清理存储数据。"""
    if body.type == "messages":
        with storage_db.get_session() as session:
            result = session.exec(delete(models.Message))
            deleted = result.rowcount or 0
            session.commit()
        log.info("存储清理：messages 表已删除 {} 条记录", deleted)
        return {"deleted": deleted}

    if body.type == "logs":
        deleted = 0
        if _LOG_DIR.is_dir():
            for item in _LOG_DIR.iterdir():
                if not item.is_file():
                    continue
                try:
                    item.unlink()
                    deleted += 1
                except OSError as e:
                    # Windows 下当前正在写入的日志文件可能被占用，跳过
                    log.warning("日志文件删除失败（跳过）：{} - {}", item.name, e)
        log.info("存储清理：日志目录已删除 {} 个文件", deleted)
        return {"deleted": deleted}

    if body.type == "database":
        if not body.confirm:
            return JSONResponse(status_code=400, content={"error": "confirm required"})
        table_models = {
            "messages": models.Message,
            "users": models.User,
            "groups": models.Group,
            "kv_store": models.KVStore,
            "active_msg_counter": models.ActiveMsgCounter,
            "audit_logs": models.AuditLog,
        }
        tables: dict[str, int] = {}
        with storage_db.get_session() as session:
            for name in _BUSINESS_TABLES:
                result = session.exec(delete(table_models[name]))
                tables[name] = result.rowcount or 0
            session.commit()
        log.warning("存储清理：database 全量清理完成，共 {} 张表", len(tables))
        await audit.record("storage.cleanup", detail={"tables": tables})
        return {"tables": tables}

    raise HTTPException(status_code=400, detail=f"不支持的清理类型：{body.type}")
