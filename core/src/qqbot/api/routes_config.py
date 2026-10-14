"""核心配置读写路由：GET 读取（secret 脱敏），PUT 写回 config/config.toml。

PUT 保存后需重启核心生效（前端负责提示）。
"""

from pathlib import Path
from typing import Any

import tomllib
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from qqbot.api import auth
from qqbot.config import CONFIG_PATH

router = APIRouter(dependencies=[Depends(auth.verify_token)])

# 允许通过 API 读写的配置键
_KEYS = ("appid", "secret", "intents", "command_prefix", "superusers", "db_path", "log_level")


class ConfigBody(BaseModel):
    appid: str | None = None
    secret: str | None = None  # 空串/None 表示不修改
    intents: bool | None = None
    command_prefix: str | None = None
    superusers: list[str] | None = None
    db_path: str | None = None
    log_level: str | None = None


def _dump_toml(data: dict[str, Any]) -> str:
    """最小 TOML 序列化：仅支持本配置需要的 str/bool/int/list[str]。"""
    lines: list[str] = []
    for key, value in data.items():
        if isinstance(value, bool):
            lines.append(f"{key} = {'true' if value else 'false'}")
        elif isinstance(value, (int, float)):
            lines.append(f"{key} = {value}")
        elif isinstance(value, list):
            items = ", ".join('"' + str(v).replace("\\", "\\\\").replace('"', '\\"') + '"' for v in value)
            lines.append(f"{key} = [{items}]")
        else:
            text = str(value).replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'{key} = "{text}"')
    return "\n".join(lines) + "\n"


@router.get("/api/config")
async def get_config() -> dict:
    """读取当前配置；secret 只返回是否已设置，不回传明文。

    config_exists 供桌面端判断是否需要展示首次运行引导页。
    """
    data: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    result = {k: data.get(k) for k in _KEYS if k != "secret" and k in data}
    result["secret_set"] = bool(data.get("secret"))
    result["config_exists"] = CONFIG_PATH.exists()
    return result


@router.put("/api/config")
async def put_config(body: ConfigBody) -> dict:
    """合并写入 config/config.toml。secret 为空不覆盖。"""
    data: dict[str, Any] = {}
    if CONFIG_PATH.exists():
        data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))

    updates = body.model_dump(exclude_none=True)
    if not updates.get("secret"):
        updates.pop("secret", None)
    for key in list(updates):
        if key not in _KEYS:
            raise HTTPException(status_code=400, detail=f"不支持的配置项：{key}")
    data.update(updates)

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(_dump_toml(data), encoding="utf-8")
    return {"ok": True, "restart_required": True}
