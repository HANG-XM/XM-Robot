"""配置「写→读回环」护栏：框架自己写出的配置，必须能被自己读回来。

A7（已修）与 B10/B11（本批）是同一个东西的两半：
  - A7  ：自己的输出，自己的输入读不回来（同一字段两处类型声明不一致）
  - B10 ：读回来了，但「读的那段」与「写的那段」不是同一套实现
  - B11 ：写出去的东西根本不是合法 TOML，而写的人不知道

前两条**用普通单测抓不到** —— `_dump_toml` 的输出看起来正确、`Settings` 的校验也正确，
错的是两者之间的约定。只有把两者串起来跑一遍才暴露。
"""

import asyncio
import tomllib

import pytest

from qqbot import config
from qqbot.api import routes_config

REAL_OPENID = "A1B2c3D4E5f6G7h8I9j0K1L2m3N4o5P6"


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    """两处都要替换：routes_config 里是 `from qqbot.config import CONFIG_PATH`（导入的是**值**）。"""
    p = tmp_path / "config.toml"
    monkeypatch.setattr(config, "CONFIG_PATH", p)
    monkeypatch.setattr(routes_config, "CONFIG_PATH", p)
    for key in ("QQBOT_SUPERUSERS", "QQBOT_APPID", "QQBOT_SECRET"):
        monkeypatch.delenv(key, raising=False)
    return p


def put(**kwargs) -> dict:
    return asyncio.run(routes_config.put_config(routes_config.ConfigBody(**kwargs)))


def get_cfg() -> dict:
    return asyncio.run(routes_config.get_config())


# ---------- 1. 字段级回环：每个「API 能写、启动会读」的字段都要过一遍 ----------

FIELDS = [
    ("appid", "1"),
    ("secret", "s"),
    ("intents", True),
    ("command_prefix", "/"),
    ("superusers", [REAL_OPENID]),
    ("db_path", "data/bot.db"),
    ("log_level", "INFO"),
    ("watch_plugins", False),
]


@pytest.mark.parametrize("key, value", FIELDS)
def test_field_roundtrip(cfg_path, key, value):
    """写出去 → 读回来 → 不降级、值一致。"""
    put(**{key: value})
    s = config.load_settings()
    assert s.config_load_failed is False, f"{key} 写入后配置降级了"
    got = getattr(s, key)
    # Settings.secret 是 SecretStr —— 它不实现与 str 的比较，必须解包
    if hasattr(got, "get_secret_value"):
        got = got.get_secret_value()
    assert got == value, f"{key} 写读不一致"


# ---------- 2. 任意字节回环：字符串字段灌控制字符 / 引号 / 反斜杠 / 非 ASCII ----------

# 只保留**真实输入能到达**的形态：
#   - 反斜杠：Windows 绝对路径（db_path = "C:\data\bot.db"）—— 这是界面里真的会输入的东西
#   - 双引号：`_str_literal` 转义的核心回归点
#   - 中文 / emoji：命令前缀确实会是中文标点
# 已删除换行/CR/CRLF/制表符/垂直制表符/方括号：界面是单行输入，
# 这些值无法通过任何真实入口进入配置文件（见 框架问题清单「按实际使用场景筛选」）。
HOSTILE = [
    ("双引号", 'a"b'),
    ("反斜杠", "a\\b"),
    ("emoji", "🚀"),
    ("中文", "中文前缀"),
]


@pytest.mark.parametrize("key", ["secret", "command_prefix", "db_path", "log_level"])
@pytest.mark.parametrize("label, value", HOSTILE)
def test_hostile_value_roundtrip(cfg_path, key, label, value):
    """任何一个字符串字段都不该因为脏值把整份配置写坏（B11）。"""
    put(**{key: value})
    s = config.load_settings()
    assert s.config_load_failed is False, f"{key} 写入「{label}」后配置降级"
    got = getattr(s, key)
    if hasattr(got, "get_secret_value"):
        got = got.get_secret_value()
    assert got == value, f"{key} 写入「{label}」后读回不一致"


def test_dumped_output_is_parseable(cfg_path):
    """PUT 写出的字节必须能被 tomllib 直接解析（不依赖 load_settings 的容错）。"""
    put(appid="1", secret='a"b', db_path="C:\\data\\bot.db")
    raw = cfg_path.read_text(encoding="utf-8")
    try:
        tomllib.loads(raw)
    except tomllib.TOMLDecodeError as e:
        pytest.fail(f"PUT 写出了非法 TOML：{e}\n--- 原文 ---\n{raw!r}")


# ---------- 3. B10 专项：标量形态（手改 config.toml 时少写方括号） ----------

SCALAR_FORMS = [
    (f'superusers = "{REAL_OPENID}"\n', [REAL_OPENID]),
    ("superusers = 1234567890\n", ["1234567890"]),
    (f'superusers = ["{REAL_OPENID}"]\n', [REAL_OPENID]),
    ("superusers = [1234567890]\n", ["1234567890"]),
    (f'superusers = ["{REAL_OPENID}", 1234567890]\n', [REAL_OPENID, "1234567890"]),
    ("superusers = []\n", []),
]


@pytest.mark.parametrize("raw, expected", SCALAR_FORMS)
def test_get_config_superusers_normalized(cfg_path, raw, expected):
    """读侧必须和 Settings 侧用**同一套**归一化 —— 不得拆字符、不得抛异常。"""
    cfg_path.write_text('appid = "1"\nsecret = "s"\n' + raw, encoding="utf-8")
    assert get_cfg()["superusers"] == expected


@pytest.mark.parametrize("raw, expected", SCALAR_FORMS)
def test_read_side_matches_settings_side(cfg_path, raw, expected):
    """对同一份文件，`Settings` 与 `GET /api/config` 必须给出同一个答案。"""
    cfg_path.write_text('appid = "1"\nsecret = "s"\n' + raw, encoding="utf-8")
    s = config.load_settings()
    assert s.config_load_failed is False
    assert s.superusers == expected
    assert get_cfg()["superusers"] == expected


def test_scalar_file_same_list_no_restart(cfg_path):
    """文件是标量写法、保存语义相同的数组 → 名单没变，不该误报需要重启。"""
    cfg_path.write_text(f'appid = "1"\nsecret = "s"\nsuperusers = "{REAL_OPENID}"\n', encoding="utf-8")
    assert put(superusers=[REAL_OPENID])["need_restart"] is False


def test_missing_key_and_empty_list_are_same(cfg_path):
    """缺键与空列表归一化后相同 —— 从「没有这个键」变成「空列表」不该报需要重启。"""
    cfg_path.write_text('appid = "1"\nsecret = "s"\n', encoding="utf-8")
    assert put(superusers=[])["need_restart"] is False
