"""配置加载模块。

从 config/config.toml 读取配置；环境变量（前缀 QQBOT_）优先级高于配置文件。
敏感字段（secret）使用 SecretStr，避免被意外打印。
"""

import json
from pathlib import Path
from typing import Annotated, Any

import tomllib
from loguru import logger
from pydantic import BaseModel, SecretStr, ValidationError, field_validator
from pydantic_settings import (
    BaseSettings,
    NoDecode,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

CONFIG_PATH = Path("config/config.toml")

# 解析 config.toml 时视为"文件损坏"的异常集合（TOML 语法错误 / 编码错误 / IO 错误）
_CONFIG_ERRORS = (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError)


def to_superuser_list(value: Any) -> list[str]:
    """把任意写法的 superusers 归一化为「非空字符串列表」（None → []）。

    历史版本声明为 list[int]，导致真实 openid（base64url 字符串）会让整份配置
    校验失败并降级、机器人不连平台（见问题清单 A7）。这里只做**形态归一化**：
    数字写法不再被拒绝，但一律按字符串保存 —— 它是否等于真实 openid 由权限层判断，
    配置层不做语义校验。

    字符串形态兼容两种环境变量写法：
      QQBOT_SUPERUSERS='["A1B2...","Z9y8..."]'  # JSON 数组
      QQBOT_SUPERUSERS=A1B2...,Z9y8...           # CSV
    """
    if value is None:
        return []
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, (list, tuple, set)):
                value = parsed
            else:
                value = [parsed]
        except (json.JSONDecodeError, ValueError):
            value = value.split(",")  # CSV 回退
    if not isinstance(value, (list, tuple, set)):
        value = [value]
    return [s for s in (str(item).strip() for item in value) if s]


class NoPrefixConfig(BaseModel):
    """无前缀命令的触发规则。"""

    private: bool = True
    group_at: bool = True
    group_all: bool = False


class Settings(BaseSettings):
    """核心配置。

    环境变量覆盖示例：
        QQBOT_APPID=xxx
        QQBOT_SECRET=xxx
        QQBOT_SUPERUSERS='["A1B2c3D4E5f6G7h8I9j0"]'   # openid 字符串数组，不是 QQ 号
    """

    model_config = SettingsConfigDict(env_prefix="QQBOT_", extra="ignore")

    # QQ 开放平台凭证
    appid: str = ""
    secret: SecretStr = SecretStr("")

    # 机器人行为
    intents: bool = True
    command_prefix: str = "/"
    superusers: Annotated[list[str], NoDecode] = []

    @field_validator("superusers", mode="before")
    @classmethod
    def _normalize_superusers(cls, v: Any) -> list[str]:
        return to_superuser_list(v)

    no_prefix: NoPrefixConfig = NoPrefixConfig()

    # 运行时
    db_path: str = "data/bot.db"
    log_level: str = "INFO"
    plugins_dir: str = "plugins"

    # config.toml 解析失败时由 _degraded_settings 置为 True（仅供 /api/status 暴露）。
    # 下面的 validator 会丢弃一切外部输入，保证它只能由代码在构造后显式赋值。
    config_load_failed: bool = False

    @field_validator("config_load_failed", mode="before")
    @classmethod
    def _reject_external_load_failed(cls, _value: Any) -> bool:
        """忽略 env / .env / config.toml 里的同名键，只允许构造后由代码赋值。

        pydantic-settings 会合并所有配置源，因此 config_load_failed=true 这类键
        一旦写进环境或配置文件，就会污染成「永久假警告」且用户无法自行修复。
        """
        return False

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # 优先级从高到低：初始化参数 > 环境变量 > .env > secrets > config/config.toml
        sources: list[PydanticBaseSettingsSource] = [
            init_settings,
            env_settings,
            dotenv_settings,
            file_secret_settings,
        ]
        if CONFIG_PATH.exists():
            try:
                # 先试读一次：TomlConfigSettingsSource 构造时解析失败会直接抛异常，
                # 损坏文件跳过该源，让 load_settings 降级为默认配置（含 ERROR 日志与失败标记）
                tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                sources.append(TomlConfigSettingsSource(settings_cls, toml_file=CONFIG_PATH))
            except _CONFIG_ERRORS:
                pass
        return tuple(sources)

    def masked_summary(self) -> dict[str, str]:
        """输出用于日志的安全摘要，敏感字段脱敏。"""
        return {
            "appid": self.appid or "(未设置)",
            "secret": "已设置" if self.secret.get_secret_value() else "(未设置)",
            "command_prefix": self.command_prefix,
            "db_path": self.db_path,
            "plugins_dir": self.plugins_dir,
            "log_level": self.log_level,
            "superusers": f"{len(self.superusers)} 个",
        }


def _degraded_settings() -> Settings:
    """降级实例：完全绕开配置源链，字段取默认值并标记加载失败。

    构造必须走 model_construct：实测 pydantic-settings 2.15 的 model_validate
    同样会合并磁盘 toml 源（字段类型损坏时二次抛错），不能用于降级路径。
    """
    settings = Settings.model_construct()
    settings.config_load_failed = True
    return settings


def _enforce_intents(settings: Settings) -> Settings:
    """订阅事件恒开（0.3.22 起）。

    `intents=false` 等价于 `Intents.none()`：机器人**一条消息都收不到**，而界面上
    看不出任何异常。这不是能交给用户选的开关（设置页与引导页已移除），所以历史
    配置里残留的 false 在启动时纠正为 true 并留一条警告 —— 否则用户会陷在
    「文件里写着 false、界面上没这个选项、机器人就是不动」且没有任何自救入口。

    刻意不把纠正结果写回 config.toml：写回会抹掉用户手写的注释与排版，而每次
    启动一条 warning 的代价远小于改坏用户的配置文件。
    """
    if not settings.intents:
        logger.warning(
            "配置 intents=false（订阅事件全关，机器人收不到任何消息），已按 0.3.22 起的"
            "规则强制改为 true；该项已不再由界面维护，可以从 config.toml 里删掉"
        )
        settings.intents = True
    return settings


def load_settings() -> Settings:
    """加载核心配置（config/config.toml，环境变量可覆盖）。

    文件损坏时降级为默认配置（空 appid/secret），标记 config_load_failed=True
    供 /api/status 暴露给前端。两类失败形态分开记录，修复动作不同：
    语法/编码/IO → 文件本身坏了，必须改文件；
    字段校验失败 → 文件语法正常、个别字段值不合法（也可能来自 QQBOT_* 环境变量）。

    三个出口都过一遍 `_enforce_intents`：订阅事件是框架的硬前提，不是可选项。
    """
    if CONFIG_PATH.exists():
        try:
            tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            # 合法 TOML 但字段类型损坏（如 appid = 123）在此处由 pydantic 校验抛出：
            # Settings() 必须留在 try 内，否则异常冒泡会导致核心在打印握手行前退出
            return _enforce_intents(Settings())
        except _CONFIG_ERRORS as e:
            logger.error(
                "配置文件无法读取或解析（语法/编码/IO）：{} → {}。已使用默认配置启动，"
                "请检查文件内容后通过设置页导入合法配置修复",
                CONFIG_PATH, e,
            )
            return _enforce_intents(_degraded_settings())
        except ValidationError as e:
            logger.error(
                "配置文件字段校验失败（TOML 语法正常，是个别字段值不合法，如 appid = 123 缺引号）："
                "{} → {}。若设置了 QQBOT_* 环境变量，请一并检查其类型。"
                "已使用默认配置启动，可通过设置页导入合法配置修复",
                CONFIG_PATH, e,
            )
            return _enforce_intents(_degraded_settings())
    return _enforce_intents(Settings())
