"""消息历史路由：供前端启动时回填最近消息。"""

from fastapi import APIRouter, Depends, Query
from sqlmodel import select

from qqbot.api import auth
from qqbot.framework.normalizer import scene_from_event_type
from qqbot.storage import models
from qqbot.storage.db import get_session

router = APIRouter(dependencies=[Depends(auth.verify_token)])


@router.get("/api/messages/recent")
async def recent_messages(limit: int = Query(default=100, ge=1, le=500)) -> dict:
    """返回最近 limit 条消息，按 timestamp 升序（前端可直接顺序追加展示）。"""
    with get_session() as session:
        statement = (
            select(models.Message)
            .order_by(models.Message.timestamp.desc(), models.Message.id.desc())
            .limit(limit)
        )
        rows = session.exec(statement).all()
        rows = list(reversed(rows))  # 升序返回
        return {
            "count": len(rows),
            "messages": [
                {
                    "msg_id": r.msg_id,
                    "event_type": r.event_type,
                    "user_openid": r.user_openid,
                    "group_openid": r.group_openid,
                    "content": r.content,
                    "message_type": r.message_type,
                    "direction": r.direction,
                    "message_scene": scene_from_event_type(r.event_type, r.group_openid),
                    "timestamp": r.timestamp,
                }
                for r in rows
            ],
        }
