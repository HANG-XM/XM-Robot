"""核心配置读写路由：GET 读取（secret 脱敏），PUT 写回 config/config.toml。

PUT 保存后需重启核心生效（前端负责提示）。
另提供 config.toml 全量导出/导入接口。
"""

from datetime import datetime
from typing import Any

import json
import tomllib
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError, field_validator

from qqbot.api import auth
from qqbot.config import CONFIG_PATH, NoPrefixConfig, to_superuser_list
from qqbot.logging import get_logger

router = APIRouter(dependencies=[Depends(auth.verify_token)])

log = get_logger("api.config")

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

    @field_validator("superusers", mode="before")
    @classmethod
    def _normalize_superusers(cls, v: Any) -> list[str] | None:
        return None if v is None else to_superuser_list(v)

    db_path: str | None = None
    log_level: str | None = None
    watch_plugins: bool | None = None
    no_prefix: NoPrefixBody | None = None


def _str_literal(value: Any) -> str:
    """生成 TOML 基本字符串字面量。

    TOML 基本字符串支持的转义（\\b \\t \\n \\f \\r \\" \\\\ \\uXXXX \\UXXXXXXXX）是
    JSON 字符串转义规则的**子集**，所以直接用 json.dumps 生成是安全的。
    手写 replace 只覆盖了 `\\` 和 `"`，漏掉换行会让整份配置文件变成非法 TOML ——
    而写入方不会报错、下次启动才降级（B11）。

    ensure_ascii=False：保留中文可读性（TOML 与 JSON 都接受裸 UTF-8）。
    """
    return json.dumps(str(value), ensure_ascii=False)


def _dump_toml(data: dict[str, Any]) -> str:
    """最小 TOML 序列化：支持 str/bool/int/list[str] 与一层嵌套表（如 [no_prefix]）。"""

    def _scalar(key: str, value: Any) -> str:
        if isinstance(value, bool):
            return f"{key} = {'true' if value else 'false'}"
        if isinstance(value, (int, float)):
            return f"{key} = {value}"
        if isinstance(value, list):
            items = ", ".join(_str_literal(v) for v in value)
            return f"{key} = [{items}]"
        return f"{key} = {_str_literal(value)}"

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


# 解析现有 config.toml 视为"文件损坏"的异常集合
_CONFIG_ERRORS = (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError)


def _backup_broken_config() -> str | None:
    """若 config.toml 存在但无法解析，先把原文原样备份，返回备份文件名。

    典型损坏是「末尾多了个引号」，前面的 appid/secret 其实完好；覆盖前留档，
    用户才有机会人工救回。备份走字节写入，因此编码损坏也能完整保留。
    """
    if not CONFIG_PATH.exists():
        return None
    try:
        raw = CONFIG_PATH.read_bytes()
    except OSError:
        return None
    try:
        tomllib.loads(raw.decode("utf-8"))
    except _CONFIG_ERRORS:
        pass
    else:
        return None  # 可正常解析，无需备份

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = CONFIG_PATH.parent / f"{CONFIG_PATH.name}.bak-{stamp}"
    idx = 1
    while bak.exists():  # 同一秒内连续损坏也不覆盖既有备份
        bak = CONFIG_PATH.parent / f"{CONFIG_PATH.name}.bak-{stamp}-{idx}"
        idx += 1
    try:
        bak.write_bytes(raw)
    except OSError as e:
        log.warning("配置备份失败，继续保存：{}", e)
        return None
    log.warning("检测到配置文件无法解析，原文已备份到 {}", bak.name)
    return bak.name


def _read_config_data() -> dict[str, Any]:
    """读取现有 config.toml；文件损坏时返回空 dict（降级），保证 UI 仍可读写修复。"""
    if not CONFIG_PATH.exists():
        return {}
    try:
        data = tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except _CONFIG_ERRORS:
        return {}
    return data if isinstance(data, dict) else {}


@router.get("/api/config")
async def get_config() -> dict:
    """读取当前配置；secret 只返回是否已设置，不回传明文。

    config_exists 表示 config.toml 已存在且包含非空 appid/secret。
    """
    data = _read_config_data()
    result = {k: data.get(k) for k in _KEYS if k != "secret" and k in data}
    result["secret_set"] = bool(data.get("secret"))
    result["no_prefix"] = {
        "private": True,
        "group_at": True,
        "group_all": False,
        **(data.get("no_prefix") or {}),
    }
    result["superusers"] = to_superuser_list(data.get("superusers"))
    result["config_exists"] = CONFIG_PATH.exists() and _has_credential(data)
    return result


@router.put("/api/config")
async def put_config(body: ConfigBody) -> dict:
    """合并写入 config/config.toml。secret 为空不覆盖。

    若 appid/secret 从空变为非空，返回 need_restart=true。
    配置文件损坏时按空配置处理：保存后整体覆盖，即完成修复（覆盖前先备份原文）。
    """
    _backup_broken_config()
    data = _read_config_data()

    old_has_credential = _has_credential(data)
    old_watch_plugins = bool(data.get("watch_plugins", False))
    old_superusers = to_superuser_list(data.get("superusers"))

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

    raw = _dump_toml(data)
    try:
        tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
        # 宁可拒绝保存，也不能把坏文件落盘：落盘后下一次启动就是整份降级、机器人掉线，
        # 而用户完全不知道是哪一步写坏的（B11）。
        log.error("序列化后的配置不是合法 TOML，已取消保存：{}", e)
        raise HTTPException(
            status_code=500,
            detail="配置序列化失败，本次改动未写入（请把该字段的值反馈给开发者）",
        )

    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(raw, encoding="utf-8")

    new_has_credential = _has_credential(data)
    new_superusers = to_superuser_list(data.get("superusers"))
    # 需重启：凭据从空变为非空，或 watch_plugins 开关发生变化，或 superusers 名单变化
    need_restart = (new_has_credential and not old_has_credential) or (
        bool(data.get("watch_plugins", False)) != old_watch_plugins
    ) or (new_superusers != old_superusers)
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


class ImportedConfig(BaseModel):
    """导入配置的独立校验模型：字段与 Settings 一致，但不复写 settings_customise_sources。

    使导入校验路径与 pydantic-settings 的内部源行为解耦，不依赖库的实现细节：
    本模型只校验请求体内容，磁盘上 config.toml 的状态不影响导入修复。
    """

    model_config = ConfigDict(extra="ignore")

    appid: str = ""
    secret: SecretStr = SecretStr("")
    intents: bool = True
    command_prefix: str = "/"
    superusers: list[str] = []

    @field_validator("superusers", mode="before")
    @classmethod
    def _normalize_superusers(cls, v: Any) -> list[str]:
        return to_superuser_list(v)

    no_prefix: NoPrefixConfig = NoPrefixConfig()
    db_path: str = "data/bot.db"
    log_level: str = "INFO"
    plugins_dir: str = "plugins"
    watch_plugins: bool = False


def _locate_line(content: str, key: str) -> int | None:
    """在 TOML 原文中定位键/表首次出现的行号（1 起），用于校验错误定位。"""
    import re

    for i, line in enumerate(content.splitlines(), start=1):
        if re.match(rf"\s*\[?{re.escape(key)}\]?\s*=", line) or line.strip() == f"[{key}]":
            return i
    return None


def _format_validation_errors(content: str, exc: ValidationError) -> str:
    """把 pydantic 校验错误逐条映射回 TOML 行号，输出可读的多行错误信息。"""
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(v) for v in err.get("loc", [])) or "(顶层)"
        line = _locate_line(content, str(err.get("loc", ("",))[0])) if err.get("loc") else None
        where = f"第 {line} 行" if line else "位置未知"
        parts.append(f"{where} {loc}: {err.get('msg', '校验失败')}")
    return "；".join(parts)


@router.post("/api/config/import")
async def import_config(body: ImportBody):
    """全量覆盖 config.toml。TOML 语法 + 字段双重校验（不读磁盘上的现有配置）。"""
    try:
        parsed = tomllib.loads(body.content)
    except tomllib.TOMLDecodeError as e:
        # TOMLDecodeError 的消息自带行号/列号
        return JSONResponse(status_code=400, content={"ok": False, "error": f"TOML 解析失败：{e}"})
    if not isinstance(parsed, dict):
        return JSONResponse(status_code=400, content={"ok": False, "error": "TOML 内容必须是键值表"})
    try:
        ImportedConfig.model_validate(parsed)
    except ValidationError as e:
        return JSONResponse(
            status_code=400,
            content={"ok": False, "error": f"配置字段校验失败：{_format_validation_errors(body.content, e)}"},
        )
    _backup_broken_config()
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(body.content, encoding="utf-8")
    return {"ok": True, "need_restart": True}
