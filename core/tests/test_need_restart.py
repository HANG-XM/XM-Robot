"""need_restart 判据回归：写进 config.toml 的任何字段变化都必须提示重启。

背景（实测确证）：
    `load_settings()` 全仓库只在 `__main__.main()` 里被调用一次；`Dispatcher` 持有启动时的
    `Settings` 对象，`_should_match_command` / `parse()` 用的都是它；`QQBotClient` 的 intents、
    `init_db` 的 db_path、`setup_logging` 的 log_level 同理。
    ⇒ **每一个落盘字段都是「启动时冻结」的，改了就必须重启才生效。**

原实现是手工列举三个条件（凭据从空变非空 / `watch_plugins` 变化 / `superusers` 变化），
已经漏了四个字段：`appid`（已有凭据时改 appid → 不提示）、`command_prefix` 与 `no_prefix`
（改了不提示，而设置页还把「命令」卡片标成「立即生效」）、`intents` / `db_path` / `log_level`。

本批把它收敛为「**读接口看到的有效配置有没有变**」—— 与 `GET /api/config` 同源，
以后加配置项不再需要改这里。
"""

import asyncio
import tomllib

import pytest

from qqbot import config
from qqbot.api import routes_config

REAL_OPENID = "A1B2c3D4E5f6G7h8I9j0K1L2m3N4o5P6"

# 一份「已经配好」的完整配置：所有可写键都在，模拟真实用户升级后的文件
FULL_BASE = (
    'appid = "1"\n'
    'secret = "s"\n'
    "intents = true\n"
    'command_prefix = "/"\n'
    "superusers = []\n"
    'db_path = "data/bot.db"\n'
    'log_level = "INFO"\n'
    "watch_plugins = false\n"
)


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    """两处都要替换（`routes_config` 里是 `from qqbot.config import CONFIG_PATH`，导入的是值）。"""
    p = tmp_path / "config.toml"
    monkeypatch.setattr(config, "CONFIG_PATH", p)
    monkeypatch.setattr(routes_config, "CONFIG_PATH", p)
    for key in (
        "QQBOT_APPID", "QQBOT_SECRET", "QQBOT_INTENTS", "QQBOT_COMMAND_PREFIX",
        "QQBOT_SUPERUSERS", "QQBOT_DB_PATH", "QQBOT_LOG_LEVEL", "QQBOT_WATCH_PLUGINS",
    ):
        monkeypatch.delenv(key, raising=False)
    return p


def put(**kwargs) -> dict:
    return asyncio.run(routes_config.put_config(routes_config.ConfigBody(**kwargs)))


def get_cfg() -> dict:
    return asyncio.run(routes_config.get_config())


# ---------- 1. 每个可写字段变化一次，都必须提示重启 ----------

CHANGES = [
    ("appid", {"appid": "2"}),
    ("secret", {"secret": "s2"}),
    ("intents", {"intents": False}),
    ("command_prefix", {"command_prefix": "!"}),
    ("superusers", {"superusers": [REAL_OPENID]}),
    ("db_path", {"db_path": "data/other.db"}),
    ("log_level", {"log_level": "DEBUG"}),
    ("watch_plugins", {"watch_plugins": True}),
    ("no_prefix", {"no_prefix": {"group_all": True}}),
]


@pytest.mark.parametrize("label, body", CHANGES, ids=[c[0] for c in CHANGES])
def test_field_change_requires_restart(cfg_path, label, body):
    cfg_path.write_text(FULL_BASE, encoding="utf-8")
    res = put(**body)
    assert res["saved"] is True
    assert res["need_restart"] is True, f"{label} 变了却没提示重启"


# ---------- 2. 值没变就不该误报 ----------

UNCHANGED = [
    ("appid", {"appid": "1"}),
    ("secret", {"secret": "s"}),
    ("secret_empty_means_keep", {"secret": ""}),
    ("intents", {"intents": True}),
    ("command_prefix", {"command_prefix": "/"}),
    ("superusers", {"superusers": []}),
    ("db_path", {"db_path": "data/bot.db"}),
    ("log_level", {"log_level": "INFO"}),
    ("watch_plugins", {"watch_plugins": False}),
    ("no_prefix", {"no_prefix": {"private": True, "group_at": True, "group_all": False}}),
]


@pytest.mark.parametrize("label, body", UNCHANGED, ids=[c[0] for c in UNCHANGED])
def test_unchanged_value_no_restart(cfg_path, label, body):
    cfg_path.write_text(FULL_BASE, encoding="utf-8")
    res = put(**body)
    assert res["need_restart"] is False, f"{label} 没变却提示需要重启"


# ---------- 3. 真实使用场景（这几条是本批要修的核心） ----------


def test_appid_change_with_existing_credential_requires_restart(cfg_path):
    """已配好后换成另一个机器人：凭据一直非空，旧实现判不出来 —— 真实可达。"""
    cfg_path.write_text('appid = "1"\nsecret = "s"\n', encoding="utf-8")
    assert put(appid="2")["need_restart"] is True


def test_command_prefix_change_requires_restart(cfg_path):
    """设置页「命令」卡片标着「立即生效」，实际必须重启（本批同时修正该标注）。"""
    cfg_path.write_text('appid = "1"\nsecret = "s"\ncommand_prefix = "/"\n', encoding="utf-8")
    assert put(command_prefix="!")["need_restart"] is True


def test_first_save_on_empty_file_requires_restart(cfg_path):
    """首启（尚无 config.toml）保存凭据 → 必须提示重启。"""
    res = put(appid="1", secret="s", intents=True, command_prefix="/",
              watch_plugins=False, superusers=[])
    assert res["need_restart"] is True


def test_settings_page_resave_no_restart(cfg_path):
    """设置页原样再存一次（界面的完整 body，文件里也全是同样的值）不该提示重启。"""
    cfg_path.write_text(FULL_BASE, encoding="utf-8")
    res = put(
        appid="1",
        intents=True,
        command_prefix="/",
        no_prefix={"private": True, "group_at": True, "group_all": False},
        watch_plugins=False,
        superusers=[],
    )
    assert res["need_restart"] is False


def test_read_side_and_restart_judgment_agree(cfg_path):
    """判据必须与 `GET /api/config` 同源：读侧看到的有效值没变 ⇔ 不提示重启。

    不许出现「读侧归一化一套、判据另一套」——那正是 B10 的成因。
    """
    cfg_path.write_text(f'appid = "1"\nsecret = "s"\nsuperusers = "{REAL_OPENID}"\n', encoding="utf-8")
    before = get_cfg()
    assert put(superusers=[REAL_OPENID])["need_restart"] is False
    assert get_cfg() == before


# ---------- 4. 不许把坏文件写坏、也不许漏报 ----------


def test_broken_file_save_requires_restart_and_backs_up(cfg_path):
    """配置文件损坏时保存（= 修复动作）必须提示重启，且原文进 .bak。"""
    cfg_path.write_text('appid = "1"\nsecret = "s\n', encoding="utf-8")  # 引号未闭合
    res = put(appid="1", secret="s", intents=True, command_prefix="/",
              watch_plugins=False, superusers=[])
    assert res["need_restart"] is True
    assert list(cfg_path.parent.glob("config.toml.bak-*")), "覆盖损坏配置前必须先备份"
    tomllib.loads(cfg_path.read_text(encoding="utf-8"))  # 落盘结果必须是合法 TOML
