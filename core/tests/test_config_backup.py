"""C4：覆盖 config.toml 之前，必须先给无法解析的原文留一份备份。

注意两点：
1. routes_config.CONFIG_PATH 是相对路径，测试必须 monkeypatch 到 tmp_path，
   否则会写到仓库里的真实配置。
2. 统一用 write_bytes 落盘。Path.write_text 在 Windows 上会把 \\n 转成 \\r\\n，
   导致字节级断言假失败。
"""

import asyncio
import tomllib

import pytest

from qqbot.api import routes_config

# 典型损坏：末尾多了一个引号，前面的 appid/secret 其实完好
BROKEN = b'appid = "12345"\nsecret = "abc"\ncommand_prefix = "!"\nbad = "oops\n'
HEALTHY = b'appid = "12345"\nsecret = "abc"\ncommand_prefix = "!"\n'


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    """把模块级 CONFIG_PATH 指向临时目录（同时覆盖相对路径带来的 cwd 依赖）。"""
    p = tmp_path / "config.toml"
    monkeypatch.setattr(routes_config, "CONFIG_PATH", p)
    return p


def _backups(cfg_path):
    return sorted(p.name for p in cfg_path.parent.glob("config.toml.bak-*"))


class TestBackupHelper:
    def test_backup_created_when_broken(self, cfg_path):
        cfg_path.write_bytes(BROKEN)
        name = routes_config._backup_broken_config()
        assert name is not None
        assert (cfg_path.parent / name).read_bytes() == BROKEN

    def test_backup_name_keeps_toml_suffix(self, cfg_path):
        """with_suffix('.bak') 会得到 config.bak，这里必须是 config.toml.bak-*。"""
        cfg_path.write_bytes(BROKEN)
        name = routes_config._backup_broken_config()
        assert name is not None
        assert name.startswith("config.toml.bak-")

    @pytest.mark.parametrize("content", [HEALTHY, b"", b'appid = 12345\n'])
    def test_no_backup_when_parsable(self, cfg_path, content):
        """语法合法（含类型错误、空文件）不算损坏，不该产生备份。"""
        cfg_path.write_bytes(content)
        assert routes_config._backup_broken_config() is None
        assert _backups(cfg_path) == []

    def test_no_backup_when_missing(self, cfg_path):
        assert routes_config._backup_broken_config() is None
        assert _backups(cfg_path) == []

    def test_broken_encoding_is_backed_up_byte_exact(self, cfg_path):
        raw = b'appid = "12345"\nsecret = "\xff\xfe"\n'
        cfg_path.write_bytes(raw)
        name = routes_config._backup_broken_config()
        assert name is not None
        assert (cfg_path.parent / name).read_bytes() == raw

    def test_repeated_backup_never_overwrites(self, cfg_path):
        cfg_path.write_bytes(BROKEN)
        n1 = routes_config._backup_broken_config()
        second = BROKEN.replace(b"12345", b"67890")
        cfg_path.write_bytes(second)
        n2 = routes_config._backup_broken_config()
        assert n1 != n2
        assert (cfg_path.parent / n1).read_bytes() == BROKEN
        assert (cfg_path.parent / n2).read_bytes() == second


class TestEndToEnd:
    def test_put_config_backs_up_before_overwrite(self, cfg_path):
        cfg_path.write_bytes(BROKEN)
        asyncio.run(routes_config.put_config(routes_config.ConfigBody(appid="999", secret="sec")))

        baks = _backups(cfg_path)
        assert len(baks) == 1, "损坏原文必须被备份"
        assert (cfg_path.parent / baks[0]).read_bytes() == BROKEN

        # 覆盖后的新文件必须能正常解析
        new = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        assert new["appid"] == "999"

    def test_put_config_no_backup_when_healthy(self, cfg_path):
        cfg_path.write_bytes(HEALTHY)
        asyncio.run(routes_config.put_config(routes_config.ConfigBody(command_prefix="?")))
        assert _backups(cfg_path) == []
        assert tomllib.loads(cfg_path.read_text(encoding="utf-8"))["command_prefix"] == "?"

    def test_import_config_backs_up_before_overwrite(self, cfg_path):
        cfg_path.write_bytes(BROKEN)
        result = asyncio.run(
            routes_config.import_config(routes_config.ImportBody(content='appid = "1"\nsecret = "s"\n'))
        )
        assert result == {"ok": True, "need_restart": True}
        baks = _backups(cfg_path)
        assert len(baks) == 1
        assert (cfg_path.parent / baks[0]).read_bytes() == BROKEN
