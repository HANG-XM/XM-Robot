"""黑名单管理路由：页面上手动添加/移除群 openid 或用户 openid。

黑名单存 KV（namespace="framework"），**立即生效**——不需要重启核心：
dispatcher 每条消息都会实时查一次 Blacklist（同一进程内对象）。
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from qqbot.api import auth
from qqbot.framework import audit
from qqbot.logging import get_logger

router = APIRouter(dependencies=[Depends(auth.verify_token)])

log = get_logger("api.blacklist")


def _blacklist(request: Request):
    bl = request.app.state.blacklist
    if bl is None:
        raise HTTPException(status_code=503, detail="黑名单组件未就绪")
    return bl


class AddBody(BaseModel):
    id: str


@router.get("/api/blacklist")
async def get_blacklist(request: Request) -> dict:
    return {"entries": _blacklist(request).entries()}


@router.post("/api/blacklist")
async def add_blacklist(body: AddBody, request: Request) -> dict:
    oid = body.id.strip()
    if not oid:
        await audit.record("blacklist.add", error="openid 不能为空")
        raise HTTPException(status_code=400, detail="openid 不能为空")
    if not _blacklist(request).add(oid):
        await audit.record("blacklist.add", target_id=oid, error="该 id 已在黑名单中")
        raise HTTPException(status_code=400, detail="该 id 已在黑名单中")
    await audit.record("blacklist.add", target_id=oid)
    return {"ok": True}


@router.delete("/api/blacklist/{oid}")
async def remove_blacklist(oid: str, request: Request) -> dict:
    if not _blacklist(request).remove(oid):
        await audit.record("blacklist.remove", target_id=oid, error="该 id 不在黑名单中")
        raise HTTPException(status_code=404, detail="该 id 不在黑名单中")
    await audit.record("blacklist.remove", target_id=oid)
    return {"ok": True}
