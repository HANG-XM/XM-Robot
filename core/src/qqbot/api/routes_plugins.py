"""插件管理与主动消息相关 HTTP 路由。

依赖 create_app 注入的 app.state：
- plugin_manager: PluginManager | None
- active_service: ActiveMessageService | None
- dispatcher: Dispatcher | None
- rich_media: RichMediaService | None（主动消息发图/文件要先上传换 file_info）
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from qqbot.api import auth
from qqbot.framework import audit
from qqbot.framework.errors import (
    ActivePermissionError,
    ActiveQuotaExceededError,
    QQBotFrameworkError,
    WakeupIntervalError,
)
from qqbot.framework.normalizer import EVENT_C2C, EVENT_GROUP_AT, MessageEvent
from qqbot.framework.rich_media import FILE_TYPES, IMAGE_EXTS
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


def _rich_media(request: Request):
    rm = getattr(request.app.state, "rich_media", None)
    if rm is None:
        raise HTTPException(status_code=503, detail="富媒体服务未初始化")
    return rm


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


@router.post("/api/plugins/scan")
async def scan_plugins(request: Request) -> dict:
    """扫描插件目录，加载运行期间新放入的插件目录（无需重启框架）。

    幂等：已在管理器里的目录（含禁用中的）一律跳过；失败的目录不影响其他目录。
    """
    pm = _plugin_manager(request)
    result = await pm.load_new()
    if not result.get("ok"):
        await audit.record("plugin.scan", error=str(result.get("error")))
    elif result.get("loaded") or result.get("failed"):
        await audit.record(
            "plugin.scan",
            target_id=",".join(result["loaded"]) or None,
            detail={"loaded": result["loaded"], "failed": result["failed"]},
        )
    return result


@router.post("/api/plugins/{name}/enable")
async def enable_plugin(name: str, request: Request) -> dict:
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    # enable 会重跑插件 on_load（恢复总线订阅），失败时返回 {"ok": False, "error"}
    result = await pm.enable(name)
    if not result.get("ok"):
        # 成功由 manager 记一条，失败只在这里补，避免重复
        await audit.record(
            "plugin.enable", target_id=name, error=str(result.get("error") or "未知错误")
        )
    return result


@router.post("/api/plugins/{name}/disable")
async def disable_plugin(name: str, request: Request) -> dict:
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    # disable 会跑插件 on_unload（摘掉总线订阅），不只是翻 enabled 布尔
    result = await pm.disable(name)
    if not result.get("ok"):
        await audit.record(
            "plugin.disable", target_id=name, error=str(result.get("error") or "未知错误")
        )
    return result


@router.post("/api/plugins/{name}/reload")
async def reload_plugin(name: str, request: Request) -> dict:
    pm = _plugin_manager(request)
    if name not in pm.plugins:
        return {"ok": False, "error": f"插件不存在：{name}"}
    # reload 内部失败回滚保留旧实例，result 为 {"ok": bool, "error": ...}
    result = await pm.reload(name)
    if not result.get("ok"):
        await audit.record(
            "plugin.reload", target_id=name, error=str(result.get("error") or "未知错误")
        )
    return result


@router.get("/api/plugins/{name}/config")
async def get_plugin_config(name: str, request: Request) -> dict:
    """读取插件配置三件套：当前生效值（KV 覆盖后）+ toml 默认值 + schema 字段说明。"""
    pm = _plugin_manager(request)
    plugin = _get_plugin(pm, name)
    meta = pm.config_meta(name)
    return {
        "config": dict(plugin.config or {}),
        "defaults": meta["defaults"],
        "schema": meta["schema"],
    }


def _validate_by_schema(body: dict[str, Any], schema: dict) -> str | None:
    """按 [config.schema] 校验提交值的类型/范围。只校验 schema 里声明的字段，
    未声明的键放行（开发者没写说明 ≠ 用户不能配）。返回错误文案或 None。"""
    for key, spec in schema.items():
        if key not in body:
            continue
        value = body[key]
        ftype = spec.get("type")
        bad = None
        if ftype == "int":
            if isinstance(value, bool) or not isinstance(value, int):
                bad = "整数"
        elif ftype == "float":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                bad = "数字"
        elif ftype == "bool":
            if not isinstance(value, bool):
                bad = "布尔值"
        elif ftype in ("string", "text"):
            if not isinstance(value, str):
                bad = "文本"
        elif ftype == "select":
            if value not in (spec.get("options") or []):
                return f"「{key}」的值不在可选项 {spec.get('options')} 里"
        if bad is not None:
            return f"「{key}」需要{bad}，实际是 {type(value).__name__}：{value!r}"
        if ftype in ("int", "float"):
            lo, hi = spec.get("min"), spec.get("max")
            if (lo is not None and value < lo) or (hi is not None and value > hi):
                return f"「{key}」超出范围 [{lo if lo is not None else '-∞'}, {hi if hi is not None else '+∞'}]：{value}"
    return None


@router.put("/api/plugins/{name}/config")
async def put_plugin_config(name: str, body: dict[str, Any], request: Request) -> dict:
    """保存插件配置 —— **差异覆盖**语义。

    提交值与 plugin.toml 当前默认值逐键比对，只把**不同**的键写进 KV：
    未被用户改过的键不落库，开发者新版本改默认值时自动跟随升级。
    （旧行为是整份快照落库，默认值一经保存就被锁死 —— 0.3.30 起改为差异。）
    """
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    schema = pm.config_meta(name)["schema"]
    error = _validate_by_schema(body, schema)
    if error is not None:
        raise HTTPException(status_code=400, detail=error)
    defaults = pm.config_meta(name)["defaults"]
    overrides = {
        k: v for k, v in body.items()
        if k not in defaults or type(defaults[k]) is not type(v) or defaults[k] != v
    }
    kv = KVStore(f"plugin_config:{name}", storage_db)
    kv.set("config", overrides)
    # 重新合并 KV 到运行中的插件实例，保存即生效（无需手动重载）
    pm.refresh_plugin_config(name)
    return {"ok": True, "overrides": sorted(overrides)}


@router.delete("/api/plugins/{name}/config")
async def reset_plugin_config(name: str, request: Request) -> dict:
    """恢复默认：清掉 KV 里的覆盖，配置回退到 plugin.toml 的 [config] 默认值。"""
    pm = _plugin_manager(request)
    _get_plugin(pm, name)
    kv = KVStore(f"plugin_config:{name}", storage_db)
    kv.delete("config")
    pm.refresh_plugin_config(name)
    return {"ok": True}


# ---------- 主动消息 ----------

class ActiveSendBody(BaseModel):
    target_id: str
    content: str = ""
    is_group: bool = False
    # 二选一：纯文本给 content；发图/文件给 file_path（本地绝对路径，由 Electron
    # 的文件选择框提供）。两个都给时按「图片 + 说明文字」一起发。
    file_path: str | None = None
    file_type: int | None = None


def _guess_file_type(file_path: str) -> int:
    """按扩展名猜 file_type：认识的图片扩展名给 1，其余一律当文件（4）。

    **不认识的扩展名判 4 而不是报错** —— 用户选了个 .tiff 时，能当文件发出去
    比「不支持该格式」有用得多；只有他显式指定 file_type=1 才拦。
    """
    ext = Path(file_path).suffix.lower().lstrip(".")
    return 1 if ext in IMAGE_EXTS else 4


async def _audit_send_failure(body: ActiveSendBody, reason: str) -> None:
    """主动消息发送失败时记一条审计。

    成功路径由 `ActiveMessageService._record_sent` 在记账末尾记（带 scene 与
    target），失败这里补 —— 否则「发了但没发出去」在操作记录页完全看不到。
    """
    await audit.record(
        "active.send_group" if body.is_group else "active.send_c2c",
        scene="group" if body.is_group else "c2c",
        target_id=body.target_id,
        error=reason,
    )


@router.post("/api/active/send")
async def active_send(body: ActiveSendBody, request: Request) -> dict:
    svc = _active_service(request)
    text = (body.content or "").strip()
    if not text and not body.file_path:
        await _audit_send_failure(body, "请填写内容或选择要发送的图片/文件")
        raise HTTPException(status_code=400, detail="请填写内容或选择要发送的图片/文件")

    media: dict | None = None
    media_meta: dict | None = None
    msg_type = 0
    if body.file_path:
        file_type = body.file_type if body.file_type is not None else _guess_file_type(body.file_path)
        if file_type not in FILE_TYPES:
            await _audit_send_failure(body, f"file_type 只能是 {sorted(FILE_TYPES)}（1 图片 / 4 文件）")
            raise HTTPException(
                status_code=400,
                detail=f"file_type 只能是 {sorted(FILE_TYPES)}（1 图片 / 4 文件）",
            )
        # 上传走 scene 对应的端点：单聊与群聊的上传接口互不通用，拿错必失败
        try:
            info = await _rich_media(request).upload_media(
                "group" if body.is_group else "c2c",
                body.target_id,
                body.file_path,
                file_type,
            )
        except QQBotFrameworkError as e:
            await _audit_send_failure(body, f"上传失败：{e}")
            raise HTTPException(status_code=400, detail=str(e)) from e
        media = {"file_info": info["file_info"]}
        media_meta = {
            "content_type": info["content_type"],
            "filename": info["filename"],
            "size": info["size"],
        }
        msg_type = 7

    try:
        if body.is_group:
            result = await svc.send_group(
                body.target_id, body.content, msg_type=msg_type,
                media=media, media_meta=media_meta,
            )
        else:
            result = await svc.send_c2c(
                body.target_id, body.content, msg_type=msg_type,
                media=media, media_meta=media_meta,
            )
    except ActiveQuotaExceededError as e:
        await _audit_send_failure(body, f"超出配额：{e}")
        raise HTTPException(status_code=429, detail=str(e)) from e
    except ActivePermissionError as e:
        await _audit_send_failure(body, f"无权限：{e}")
        raise HTTPException(status_code=403, detail=str(e)) from e
    except RuntimeError as e:
        # BotAPI 未注入（未配置凭据或客户端未就绪）：503 而非 500
        await _audit_send_failure(body, f"核心未就绪：{e}")
        return JSONResponse(status_code=503, content={"ok": False, "error": "核心未就绪", "detail": str(e)})
    except Exception as e:  # noqa: BLE001 - 兜底：透出详细错误而非裸 500
        await _audit_send_failure(body, f"发送失败：{e!r}")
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
