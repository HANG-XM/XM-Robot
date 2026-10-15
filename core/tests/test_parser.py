"""命令解析器测试（`qqbot.command.parser.parse`）。

覆盖 dispatcher 必经的第一步：把消息文本切成（命令名, 参数列表）。
全部是纯函数断言，无 I/O、无异步、无 monkeypatch。
"""

import pytest

from qqbot.command.parser import parse


# ---------------- 正常路径：带前缀 ----------------

def test_basic_command_with_args():
    assert parse("/echo hello world", "/") == ("echo", ["hello", "world"])


def test_command_without_args():
    assert parse("/echo", "/") == ("echo", [])


def test_extra_spaces_are_collapsed():
    # 多余空格（含尾随）不影响切分
    assert parse("/echo   a   b ", "/") == ("echo", ["a", "b"])


def test_leading_spaces_before_prefix_are_tolerated():
    # 先 strip 再判前缀，所以行首空格不阻止匹配
    assert parse("  /echo a", "/") == ("echo", ["a"])


def test_command_name_is_lowercased():
    # 命令名统一小写（参数保持原样）
    assert parse("/ECHO Hi", "/") == ("echo", ["Hi"])


def test_multi_char_prefix():
    assert parse("!!ping now", "!!") == ("ping", ["now"])


def test_tab_and_newline_are_whitespace():
    assert parse("/echo\tx", "/") == ("echo", ["x"])
    assert parse("/echo\nhello", "/") == ("echo", ["hello"])


# ---------------- 正常路径：空前缀 ----------------

def test_empty_prefix_matches_bare_text():
    # prefix 为空串时不做前缀判断，直接切分
    assert parse("echo a", "") == ("echo", ["a"])


def test_empty_prefix_strips_surrounding_space():
    # strip 后再 split：行首空格与内部多余空格都被吃掉，但参数 "a" 仍在
    assert parse("  echo   a  ", "") == ("echo", ["a"])


def test_empty_prefix_keeps_slash_as_part_of_name():
    # prefix 为空 ⇒ "/echo" 的命令名就是 "/echo"（这正是 no_prefix 模式下
    # `_should_match_command` 先做前缀判断的原因，parse 本身不管）
    assert parse("/echo", "") == ("/echo", [])


# ---------------- 边界：应返回 None ----------------

def test_empty_content_returns_none():
    assert parse("", "/") is None


def test_whitespace_only_content_returns_none():
    assert parse("   ", "/") is None


def test_prefix_only_returns_none():
    # "/" 后面没有命令名
    assert parse("/", "/") is None


def test_prefix_plus_spaces_returns_none():
    assert parse("/   ", "/") is None


def test_missing_prefix_returns_none():
    assert parse("echo a", "/") is None


def test_wrong_prefix_returns_none():
    assert parse("!echo a", "/") is None


def test_prefix_only_with_empty_prefix_mode_returns_none():
    assert parse("   ", "") is None


# ---------------- 契约钉死：参数不做任何处理 ----------------

@pytest.mark.parametrize(
    "content,prefix,expected",
    [
        ("/echo --flag=1", "/", ("echo", ["--flag=1"])),
        ("/echo 中文 参数", "/", ("echo", ["中文", "参数"])),
        ("/echo a=b c", "/", ("echo", ["a=b", "c"])),
        ("/echo ''", "/", ("echo", ["''"])),
    ],
)
def test_args_are_passed_through_untouched(content, prefix, expected):
    # parse 不解析引号、不做类型转换、不剥离任何字符 —— 参数原样交给插件
    assert parse(content, prefix) == expected
