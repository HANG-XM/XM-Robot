"""A7 回归：superusers 必须能承载真实 openid，且「框架写出的配置」必须能被自己读回。

这是本项目第一条**跨边界回环测试**：不测某个函数的行为，而是测
「写接口的产出 → 读接口的输入」这条链是否自洽。A7 正是单测各自绿、回环才红的类型。

两个必须注意的坑：
1. `routes_config` 里是 `from qqbot.config import CONFIG_PATH` —— 它**导入的是值不是模块属性**，
   所以 monkeypatch 必须**两处都打**（`config.CONFIG_PATH` 与 `routes_config.CONFIG_PATH`），
   只打一处会让另一半写到仓库里的真实配置。
2. 测试涉及环境变量时必须先清掉 QQBOT_* 残留，否则本机环境会污染结果。
"""

import asyncio
import tomllib

import pytest

from qqbot import config
from qqbot.api import routes_config

# 真实 openid 形态：base64url，字母数字混排，长度不定
REAL_OPENID = "A1B2c3D4E5f6G7h8I9j0K1L2m3N4o5P6"
SECOND_OPENID = "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4"


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    """同时替换 config 与 routes_config 两处的 CONFIG_PATH。"""
    p = tmp_path / "config.toml"
    monkeypatch.setattr(config, "CONFIG_PATH", p)
    monkeypatch.setattr(routes_config, "CONFIG_PATH", p)
    for key in ("QQBOT_SUPERUSERS", "QQBOT_APPID", "QQBOT_SECRET"):
        monkeypatch.delenv(key, raising=False)
    return p


class TestReadAcceptsRealOpenid:
    """读侧：真实 openid 不能让配置降级。"""

    def test_settings_accepts_real_openid(self, cfg_path):
        cfg_path.write_text(
            f'appid = "123"\nsecret = "s"\nsuperusers = ["{REAL_OPENID}"]\n', encoding="utf-8"
        )
        s = config.load_settings()
        assert s.config_load_failed is False, "真实 openid 不得触发降级"
        assert s.superusers == [REAL_OPENID]

    def test_legacy_int_writing_still_readable(self, cfg_path):
        """旧写法（int 列表 / 纯数字字符串）必须仍可读，且统一归一化为字符串。"""
        cfg_path.write_text('superusers = [1234567890]\n', encoding="utf-8")
        s = config.load_settings()
        assert s.config_load_failed is False
        assert s.superusers == ["1234567890"]

    @pytest.mark.parametrize("raw, expected", [("superusers = []", []), ("", [])])
    def test_empty_and_missing_key(self, cfg_path, raw, expected):
        cfg_path.write_text(raw, encoding="utf-8")
        s = config.load_settings()
        assert s.config_load_failed is False
        assert s.superusers == expected

    def test_env_var_json_and_csv(self, cfg_path, monkeypatch):
        monkeypatch.setenv("QQBOT_SUPERUSERS", f'["{REAL_OPENID}"]')
        assert config.load_settings().superusers == [REAL_OPENID]
        monkeypatch.setenv("QQBOT_SUPERUSERS", f"{REAL_OPENID},{SECOND_OPENID}")
        assert config.load_settings().superusers == [REAL_OPENID, SECOND_OPENID]


class TestWriteReadRoundtrip:
    """写侧：框架自己的产出必须能被自己读回（A7 的真正护栏）。"""

    def test_put_config_then_load(self, cfg_path):
        asyncio.run(
            routes_config.put_config(
                routes_config.ConfigBody(appid="1", secret="s", superusers=[REAL_OPENID])
            )
        )
        # 产出物本身是合法 TOML，且写成字符串数组
        raw = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        assert raw["superusers"] == [REAL_OPENID]

        s = config.load_settings()
        assert s.config_load_failed is False, "PUT 的产出物必须能被 load_settings 读回"
        assert s.superusers == [REAL_OPENID]

    def test_import_config_accepts_real_openid(self, cfg_path):
        content = f'appid = "1"\nsecret = "s"\nsuperusers = ["{REAL_OPENID}"]\n'
        result = asyncio.run(routes_config.import_config(routes_config.ImportBody(content=content)))
        assert result == {"ok": True, "need_restart": True}
        assert config.load_settings().superusers == [REAL_OPENID]


class TestNeedRestart:
    """本批顺带修的：改 superusers 也必须提示重启（见第三节说明）。"""

    def test_superusers_change_requires_restart(self, cfg_path):
        cfg_path.write_text('appid = "1"\nsecret = "s"\nsuperusers = []\n', encoding="utf-8")
        res = asyncio.run(routes_config.put_config(routes_config.ConfigBody(superusers=[REAL_OPENID])))
        assert res["need_restart"] is True

    def test_unchanged_superusers_no_restart(self, cfg_path):
        cfg_path.write_text(f'appid = "1"\nsecret = "s"\nsuperusers = ["{REAL_OPENID}"]\n', encoding="utf-8")
        res = asyncio.run(routes_config.put_config(routes_config.ConfigBody(superusers=[REAL_OPENID])))
        assert res["need_restart"] is False, "值没变不该误报需要重启"

    def test_order_change_requires_restart(self, cfg_path):
        cfg_path.write_text(f'superusers = ["{REAL_OPENID}"]\n', encoding="utf-8")
        res = asyncio.run(
            routes_config.put_config(routes_config.ConfigBody(superusers=[SECOND_OPENID, REAL_OPENID]))
        )
        assert res["need_restart"] is True
