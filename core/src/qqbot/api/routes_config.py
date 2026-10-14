"""核心配置读写路由：GET 读取（secret 脱敏），PUT 写回 config/config.toml。

PUT 保存后需重启核心生效（前端负责提示）。
另提供 config.toml 全量导出/导入接口。
"""

from typing import Any

import tomllib
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ValidationError

from qqbot.api import auth
from qqbot.config import CONFIG_PATH, Settings

router = APIRouter(dependencies=[Depends(auth.verify_token)])

# 允许通过 API 读写的配置键
_KEYS = ("appid", "secret", "intents", "command_prefix", "superusers", "db_path", "log_level", "watch_plugins")


class NoPrefixBody(BaseModel):
    private: bool | None = None
    group_at: bool | None = None
    group_all: bool | None = None


class ConfigBody(BaseModel):
    appid: str | None = None
    secret: str | None = None  # 空串/None 表示不修改
    intents: bool | None = None
    command_prefix: str | None = None
    superusers: list[str] | None = None
    db_path: str | None = None
    log_level: str | None = None
    watch_plugins: bool | None = None
    no_prefix: NoPrefixBody | None = None


def _dump_toml(data: dict[str, Any]) -> str:
    """最小 TOML 序列化：支持 str/bool/int/list[str] 与一层嵌套表（如 [no_prefix]）。"""

    def _scalar(key: str, value: Any) -> str:
        if isinstance(value, bool):
            return f"{key} = {'true' if value else 'false'}"
        if isinstance(value, (int, float)):
            return f"{key} = {value}"
        if isinstance(value, list):
            items = ", ".join('"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"' for v in value)
            return f"{key} = [{items}]"
        text = str(value).replace("\\", "\\\\").replace('"', '\\"')
        return f'{key} = "{text}"'

    lines: list[str] = []
    tables: list[tuple[str, dict]] = []
    for key, value in data.items():
        if isinstance(value, dict):
            tables.append((key, value))
        else:
            lines.append(_scalar(key, value))
    for key, table in tables:
        lines.append("")
        lines.append(f"[{key}]")
        lines.extend(_scalar(k, v) for k, v in table.items())
    return "\n".join(lines) + "\n"


def _has_credential(data: dict[str, Any]) -> bool:
    """判断配置中是否已填写非空 appid 和 secret。"""
    return bool(data.get("appid")) and bool(data.get("secret"))


@router.get("/api/config")
async def get_config() -> dict:
    """读取当前配置；secret 只返回是否已设置，不回传明文。

    config_exists 表示 config.toml 已存在且包含非空 appid/secret。
    """
    data: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    result = {k: data.get(k) for k in _KEYS if k != "secret" and k in data}
    result["secret_set"] = bool(data.get("secret"))
    result["no_prefix"] = {
        "private": True,
        "group_at": True,
        "group_all": False,
        **(data.get("no_prefix") or {}),
    }
    result["config_exists"] = CONFIG_PATH.exists() and _has_credential(data)
    return result


@router.put("/api/config")
async def put_config(body: ConfigBody) -> dict:
    """合并写入 config/config.toml。secret 为空不覆盖。

    若 appid/secret 从空变为非空，返回 need_restart=true。
    """
    data: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    old_has_credential = _has_credential(data)
    old_watch_plugins = bool(data.get("watch_plugins", False))

    updates = body.model_dump(exclude_none=True)
    if not updates.get("secret"):
        updates.pop("secret", None)
    # 嵌套表单独合并，不参与顶层键白名单校验
    no_prefix = updates.pop("no_prefix", None)
    if no_prefix is not None:
        current = data.get("no_prefix") or {}
        current.update(no_prefix)
        data["no_prefix"] = current
    for key in list(updates):
        if key not in _KEYS:
            raise HTTPException(status_code=400, detail=f"不支持的配置项：{key}")
    data.update(updates)

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(_dump_toml(data), encoding="utf-8")

    new_has_credential = _has_credential(data)
    # 需重启：凭据从空变为非空，或 watch_plugins 开关发生变化
    need_restart = (new_has_credential and not old_has_credential) or (
        bool(data.get("watch_plugins", False)) != old_watch_plugins
    )
    return {"saved": True, "need_restart": need_restart}


@router.get("/api/config/export")
async def export_config() -> PlainTextResponse:
    """导出 config.toml 原文（text/plain）。"""
    if CONFIG_PATH.exists():
        content = CONFIG_PATH.read_text(encoding="utf-8")
    else:
        content = ""
    return PlainTextResponse(content, media_type="text/plain; charset=utf-8")


class ImportBody(BaseModel):
    content: str


@router.post("/api/config/import")
async def import_config(body: ImportBody):
    """全量覆盖 config.toml。TOML 语法 + Settings 字段双重校验。"""
    try:
        parsed = tomllib.loads(body.content)
    except tomllib.TOMLDecodeError as e:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"TOML 解析失败：{e}"})
    if not isinstance(parsed, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "TOML 内容必须是键值表"})
    # model_validate 只校验字段类型，不触发 settings 外部源合并
    try:
        Settings.model_validate(parsed)
    except ValidationError as e:
        return JSONResponse(status_code=400, content={"ok": False, "error": f"配置字段校验失败：{e}"})
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(body.content, encoding="utf-8")
    return {"ok": True, "need_restart": True}
