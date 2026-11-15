"""订阅事件（intents）恒开：历史配置里的 false 必须在启动时被纠正。

为什么这不是「一个可以交给用户选的开关」：`build_intents(False)` 返回
`Intents.none()`，机器人**一条消息都收不到**，而界面上看不出任何异常。
0.3.22 起设置页与引导页都移除了这个开关，核心负责兜住老配置。

护栏点：三个出口（正常 / 语法错降级 / 字段校验失败降级）都要纠正，
漏一个就会出现「配置坏了的时候刚好收不到消息」这种最难查的组合。
"""

import pytest

from qqbot import config


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    p = tmp_path / "config.toml"
    monkeypatch.setattr(config, "CONFIG_PATH", p)
    for key in ("QQBOT_APPID", "QQBOT_SECRET", "QQBOT_INTENTS", "QQBOT_SUPERUSERS"):
        monkeypatch.delenv(key, raising=False)
    return p


def _write(path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def test_intents_false_is_forced_true(cfg_path):
    _write(cfg_path, 'appid = "1"\nintents = false\n')
    s = config.load_settings()
    assert s.intents is True, "intents=false 会让机器人一条消息都收不到，必须纠正"
    assert s.appid == "1", "纠正 intents 不该顺手改掉别的字段"


def test_intents_true_stays_true(cfg_path):
    _write(cfg_path, 'appid = "1"\nintents = true\n')
    assert config.load_settings().intents is True


def test_intents_default_when_absent(cfg_path):
    _write(cfg_path, 'appid = "1"\n')
    assert config.load_settings().intents is True


def test_intents_forced_on_toml_syntax_error(cfg_path):
    """配置语法坏掉走降级路径：默认值本来就是 true，这里钉死它不会变成 false。"""
    _write(cfg_path, 'appid = "1\nintents = false\n')  # 缺右引号
    s = config.load_settings()
    assert s.config_load_failed is True
    assert s.intents is True


def test_intents_forced_on_validation_error(cfg_path):
    """字段类型不合法（appid 写成数字）也走降级：同样是 true。"""
    _write(cfg_path, "appid = 123\nintents = false\n")
    s = config.load_settings()
    assert s.config_load_failed is True
    assert s.intents is True


def test_env_override_false_is_also_forced(cfg_path, monkeypatch):
    """环境变量 QQBOT_INTENTS=false 同样不放行 —— 纠正点在 load_settings 出口，不在文件。"""
    _write(cfg_path, 'appid = "1"\n')
    monkeypatch.setenv("QQBOT_INTENTS", "false")
    assert config.load_settings().intents is True
