"""配置加载模块。

从 config/config.toml 读取配置；环境变量（前缀 QQBOT_）优先级高于配置文件。
敏感字段（secret）使用 SecretStr，避免被意外打印。
"""

from pathlib import Path

import tomllib
from loguru import logger
from pydantic import BaseModel, SecretStr, ValidationError
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    TomlConfigSettingsSource,
)

CONFIG_PATH = Path("config/config.toml")

# 解析 config.toml 时视为"文件损坏"的异常集合（TOML 语法错误 / 编码错误 / IO 错误）
_CONFIG_ERRORS = (tomllib.TOMLDecodeError, UnicodeDecodeError, OSError)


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
        QQBOT_SUPERUSERS='[10000, 10001]'
    """

    model_config = SettingsConfigDict(env_prefix="QQBOT_", extra="ignore")

    # QQ 开放平台凭证
    appid: str = ""
    secret: SecretStr = SecretStr("")

    # 机器人行为
    intents: bool = True
    command_prefix: str = "/"
    superusers: list[int] = []
    no_prefix: NoPrefixConfig = NoPrefixConfig()

    # 运行时
    db_path: str = "data/bot.db"
    log_level: str = "INFO"
    plugins_dir: str = "plugins"
    # 插件热重载监听（生产默认关闭，修改后需重启核心生效）
    watch_plugins: bool = False

    # config.toml 解析失败时由 load_settings 置为 True（不来自外部源，仅供 /api/status 暴露）
    config_load_failed: bool = False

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


def load_settings() -> Settings:
    """加载核心配置（config/config.toml，环境变量可覆盖）。

    文件损坏时降级为默认配置（空 appid/secret），标记 config_load_failed=True
    供 /api/status 暴露给前端。两类失败形态分开记录，修复动作不同：
    语法/编码/IO → 文件本身坏了，必须改文件；
    字段校验失败 → 文件语法正常、个别字段值不合法（也可能来自 QQBOT_* 环境变量）。
    """
    if CONFIG_PATH.exists():
        try:
            tomllib.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            # 合法 TOML 但字段类型损坏（如 appid = 123）在此处由 pydantic 校验抛出：
            # Settings() 必须留在 try 内，否则异常冒泡会导致核心在打印握手行前退出
            return Settings()
        except _CONFIG_ERRORS as e:
            logger.error(
                "配置文件无法读取或解析（语法/编码/IO）：{} → {}。已使用默认配置启动，"
                "请检查文件内容后通过设置页导入合法配置修复",
                CONFIG_PATH, e,
            )
            return _degraded_settings()
        except ValidationError as e:
            logger.error(
                "配置文件字段校验失败（TOML 语法正常，是个别字段值不合法，如 appid = 123 缺引号）："
                "{} → {}。若设置了 QQBOT_* 环境变量，请一并检查其类型。"
                "已使用默认配置启动，可通过设置页导入合法配置修复",
                CONFIG_PATH, e,
            )
            return _degraded_settings()
    return Settings()
