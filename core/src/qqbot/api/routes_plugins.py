"""插件管理与主动消息相关 HTTP 路由。

依赖 create_app 注入的 app.state：
- plugin_manager: PluginManager | None
- active_service: ActiveMessageService | None
- dispatcher: Dispatcher | None
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from qqbot.api import auth
from qqbot.framework.errors import (
    ActivePermissionError,
    ActiveQuotaExceededError,
    WakeupIntervalError,
)
from qqbot.framework.normalizer import EVENT_C2C, EVENT_GROUP_AT, MessageEvent
from qqbot.storage import db as storage_db
from qqbot.storage.kv import KVStore

router = APIRouter(dependencies=[Depends(auth.verify_token)])


# ---------- 依赖解析 ----------

def _plugin_manager(request: Request):
    pm = request.app.state.plugin_manager
    if pm is None:
        raise HTTPException(status_code=503, detail="插件系统未初始化")
    return pm


def _active_service(request: Request):
    svc = request.app.state.active_service
    if svc is None:
        raise HTTPException(status_code=503, detail="主动消息服务未初始化")
    return svc


def _dispatcher(request: Request):
    dp = request.app.state.dispatcher
    if dp is None:
        raise HTTPException(status_code=503, detail="分发器未初始化")
    return dp


def _get_plugin(pm, name: str):
    plugin = pm.plugins.get(name)
    if plugin is None:
        raise HTTPException(status_code=404, detail=f"插件不存在：{name}")
    return plugin


# ---------- 插件管理 ----------

@router.get("/api/plugins")
async def list_plugins(request: Request) -> list[dict]:
    """插件元数据列表。"""
    return _plugin_manager(request).list_plugins()


@router.post("/api/plugins/{name}/enable")
async def enable_plugin(name: str, request: Request) -> dict:
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    # enable 会重跑插件 on_load（恢复总线订阅），失败时返回 {"ok": False, "error"}
    return await pm.enable(name)


@router.post("/api/plugins/{name}/disable")
async def disable_plugin(name: str, request: Request) -> dict:
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    # disable 会跑插件 on_unload（摘掉总线订阅），不只是翻 enabled 布尔
    return await pm.disable(name)


@router.post("/api/plugins/{name}/reload")
async def reload_plugin(name: str, request: Request) -> dict:
    pm = _plugin_manager(request)
    if name not in pm.plugins:
        return {"ok": False, "error": f"插件不存在：{name}"}
    # reload 内部失败回滚保留旧实例，result 为 {"ok": bool, "error": ...}
    return await pm.reload(name)


@router.get("/api/plugins/{name}/config")
async def get_plugin_config(name: str, request: Request) -> dict:
    """读取插件配置：KV 覆盖值优先，缺省回退到 plugin.toml 的 [config]。"""
    pm = _plugin_manager(request)
    plugin = _get_plugin(pm, name)
    kv = KVStore(f"plugin_config:{name}", storage_db)
    return kv.get("config", default=plugin.config or {})


@router.put("/api/plugins/{name}/config")
async def put_plugin_config(name: str, body: dict[str, Any], request: Request) -> dict:
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    kv = KVStore(f"plugin_config:{name}", storage_db)
    kv.set("config", body)
    # 重新合并 KV 到运行中的插件实例，保存即生效（无需手动重载）
    pm.refresh_plugin_config(name)
    return {"ok": True}


# ---------- 主动消息 ----------

class ActiveSendBody(BaseModel):
    target_id: str
    content: str
    is_group: bool = False


@router.post("/api/active/send")
async def active_send(body: ActiveSendBody, request: Request) -> dict:
    svc = _active_service(request)
    try:
        if body.is_group:
            result = await svc.send_group(body.target_id, body.content)
        else:
            result = await svc.send_c2c(body.target_id, body.content)
    except ActiveQuotaExceededError as e:
        raise HTTPException(status_code=429, detail=str(e)) from e
    except ActivePermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except RuntimeError as e:
        # BotAPI 未注入（未配置凭据或客户端未就绪）：503 而非 500
        return JSONResponse(status_code=503, content={"ok": False, "error": "核心未就绪", "detail": str(e)})
    except Exception as e:  # noqa: BLE001 - 兜底：透出详细错误而非裸 500
        return JSONResponse(status_code=500, content={"ok": False, "error": f"发送失败：{e!r}"})
    return {"ok": True, "result": result}


class WakeupBody(BaseModel):
    user_openid: str
    content: str


@router.post("/api/active/wakeup")
async def active_wakeup(body: WakeupBody, request: Request) -> dict:
    svc = _active_service(request)
    try:
        result = await svc.wakeup(body.user_openid, body.content)
    except WakeupIntervalError as e:
        raise HTTPException(status_code=429, detail=str(e)) from e
    except ActivePermissionError as e:
        raise HTTPException(status_code=403, detail=str(e)) from e
    except RuntimeError as e:
        # BotAPI 未注入（未配置凭据或客户端未就绪）：503 而非 500
        return JSONResponse(status_code=503, content={"ok": False, "error": "核心未就绪", "detail": str(e)})
    except Exception as e:  # noqa: BLE001 - 兜底：透出详细错误而非裸 500
        return JSONResponse(status_code=500, content={"ok": False, "error": f"发送失败：{e!r}"})
    return {"ok": True, "result": result}


@router.get("/api/active/quota")
async def active_quota(request: Request) -> dict:
    return _active_service(request).get_quota()


# ---------- 命令模拟 ----------

class CommandBody(BaseModel):
    content: str
    user_openid: str
    group_openid: str | None = None


@router.post("/api/command")
async def simulate_command(body: CommandBody, request: Request) -> dict:
    """手动模拟一条命令消息，走完整分发链路（含权限与插件执行）。"""
    import time
    import uuid

    dp = _dispatcher(request)
    is_group = bool(body.group_openid)
    event = MessageEvent(
        id=f"SIM-{uuid.uuid4().hex[:12]}",
        event_type=EVENT_GROUP_AT if is_group else EVENT_C2C,
        timestamp=int(time.time()),
        user_openid=body.user_openid,
        group_openid=body.group_openid,
        msg_id=f"SIMMSG-{uuid.uuid4().hex[:12]}",
        content=body.content,
        message_scene="group" if is_group else "c2c",
    )
    result = await dp.dispatch(event)
    # 三种情况分开表达，避免 "ok=false + error=null" 这种无法区分"没命中"和"执行失败"的第三态：
    #   not_matched —— 不是命令（没命中任何命令）
    #   ok          —— 命中且 handler 未抛异常
    #   failed      —— 命中但失败（permission / disabled / exception），error 有值
    status = "not_matched" if result.matched is None else ("ok" if result.sent else "failed")
    return {"status": status, "matched": result.matched, "error": result.error}
