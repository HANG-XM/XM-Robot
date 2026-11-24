"""消息历史路由：前端历史回填、条件检索与 CSV 导出。"""

import csv
import io
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlmodel import select

from qqbot.api import auth
from qqbot.framework.normalizer import load_author, load_media, scene_from_event_type
from qqbot.storage import models
from qqbot.storage.db import get_session

router = APIRouter(dependencies=[Depends(auth.verify_token)])

# 导出行数上限：CSV 在内存里拼装，超限直接拒绝，避免把核心进程内存打爆
_EXPORT_ROW_LIMIT = 100_000


def _escape_like(keyword: str) -> str:
    """LIKE 通配符转义：让用户输入按字面匹配（\\ → % → _ 的顺序不能反）。"""
    return keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _query_messages(
    *,
    direction: str | None,
    user_openid: str | None,
    group_openid: str | None,
    keyword: str | None,
    start_ts: int | None,
    end_ts: int | None,
):
    """按条件构建消息查询（不排序，排序由 _ordered 统一加）。"""
    statement = select(models.Message)
    if direction:
        statement = statement.where(models.Message.direction == direction)
    if user_openid:
        statement = statement.where(models.Message.user_openid == user_openid)
    if group_openid:
        statement = statement.where(models.Message.group_openid == group_openid)
    if keyword:
        statement = statement.where(
            models.Message.content.like(f"%{_escape_like(keyword)}%", escape="\\")
        )
    if start_ts is not None:
        statement = statement.where(models.Message.timestamp >= start_ts)
    if end_ts is not None:
        statement = statement.where(models.Message.timestamp <= end_ts)
    return statement


def _ordered(statement, order: str):
    """时间排序：timestamp + id 双键，同秒消息次序稳定（asc/desc 互为镜像）。"""
    if order == "asc":
        return statement.order_by(models.Message.timestamp.asc(), models.Message.id.asc())
    return statement.order_by(models.Message.timestamp.desc(), models.Message.id.desc())


def _message_item(r: models.Message) -> dict:
    """单条消息的 API payload（recent / search 共用同一结构）。

    `media` 是解析后的附件列表（无附件 / 脏数据都为 None），前端靠它渲染
    图片缩略图；老库补列后这一批行全是 None，行为与加列前一致。
    `blocked` 是黑名单拦截标记：True 表示这条只入库备查、没被处理（老行 NULL → False）。
    """
    return {
        "msg_id": r.msg_id,
        "event_type": r.event_type,
        "user_openid": r.user_openid,
        "group_openid": r.group_openid,
        "content": r.content,
        "message_type": r.message_type,
        "media": load_media(r.media),
        # 作者信息（昵称/头像 dict，0.3.28 起入库；老行 None → 前端退 openid）
        "author": load_author(r.author),
        "direction": r.direction,
        "message_scene": scene_from_event_type(r.event_type, r.group_openid),
        "blocked": bool(r.blocked),
        "timestamp": r.timestamp,
    }


@router.get("/api/messages/recent")
async def recent_messages(limit: int = Query(default=100, ge=1, le=500)) -> dict:
    """返回最近 limit 条消息，按 timestamp 升序（前端可直接顺序追加展示）。"""
    with get_session() as session:
        statement = _ordered(select(models.Message), "desc").limit(limit)
        rows = session.exec(statement).all()
        rows = list(reversed(rows))  # 升序返回
        return {
            "count": len(rows),
            "messages": [_message_item(r) for r in rows],
        }


@router.get("/api/messages")
async def search_messages(
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    direction: str | None = Query(default=None),
    user_openid: str | None = Query(default=None),
    group_openid: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    start_ts: int | None = Query(default=None),
    end_ts: int | None = Query(default=None),
    order: str = Query(default="desc", pattern="^(asc|desc)$"),
) -> dict:
    """按条件分页检索消息。order=asc 旧在前 / desc 新在前。"""
    with get_session() as session:
        base = _query_messages(
            direction=direction,
            user_openid=user_openid,
            group_openid=group_openid,
            keyword=keyword,
            start_ts=start_ts,
            end_ts=end_ts,
        )
        total = session.exec(select(func.count()).select_from(base.subquery())).one()
        rows = session.exec(
            _ordered(base, order).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return {
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": [_message_item(r) for r in rows],
        }


@router.get("/api/messages/export")
async def export_messages(
    direction: str | None = Query(default=None),
    user_openid: str | None = Query(default=None),
    group_openid: str | None = Query(default=None),
    keyword: str | None = Query(default=None),
    start_ts: int | None = Query(default=None),
    end_ts: int | None = Query(default=None),
) -> StreamingResponse:
    """导出符合条件的消息为 CSV（UTF-8 BOM，Excel 直接打开不乱码）。"""
    filters = dict(
        direction=direction,
        user_openid=user_openid,
        group_openid=group_openid,
        keyword=keyword,
        start_ts=start_ts,
        end_ts=end_ts,
    )
    with get_session() as session:
        statement = _ordered(_query_messages(**filters), "asc").limit(_EXPORT_ROW_LIMIT + 1)
        rows = session.exec(statement).all()

    if len(rows) > _EXPORT_ROW_LIMIT:
        raise HTTPException(
            status_code=400,
            detail=f"导出数据超过 {_EXPORT_ROW_LIMIT} 行，请缩小时间范围或增加过滤条件",
        )

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\r\n")
    writer.writerow(
        [
            "id",
            "timestamp",
            "direction",
            "scene",
            "message_type",
            "user_openid",
            "group_openid",
            "msg_id",
            "content",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                r.id,
                r.timestamp,
                r.direction,
                scene_from_event_type(r.event_type, r.group_openid),
                r.message_type,
                r.user_openid or "",
                r.group_openid or "",
                r.msg_id or "",
                r.content or "",
            ]
        )
    # BOM 前缀：Excel 识别 UTF-8 的关键
    payload = b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")
    filename = f"messages_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        iter([payload]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
