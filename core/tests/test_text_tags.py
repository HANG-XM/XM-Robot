"""Markdown 内嵌标签构造（@用户 / @全部成员 / 指令文字链）。

官方「文本交互」页（2026-10-26）把旧写法 `<@userid>` / `@everyone` 标为即将弃用，
新标签是 `<qqbot-at-user id="..." />` 与 `<qqbot-at-everyone />`；另有一套「文字链」
指令标签 `<qqbot-cmd-input text="..." />`（点击把文本填进输入框）。

这里**只测构造与校验**，不测它能不能发出去 —— 标签是否生效取决于平台（群聊 @用户
仅 markdown 支持、@全体需要机器人是群管理员且每群每天 1 次、回车指令仅单聊生效），
本地无法验证。
"""

import pytest

from qqbot.framework.text_tags import AT_EVERYONE, at_user, cmd_input


def test_at_user_builds_official_tag():
    """官方格式：`<qqbot-at-user id="" />`（属性带引号、自闭合前有空格）。"""
    assert (
        at_user("5AD88279EDE0A24C6E9F1B0A1B2C3D4E")
        == '<qqbot-at-user id="5AD88279EDE0A24C6E9F1B0A1B2C3D4E" />'
    )


def test_at_user_strips_surrounding_space():
    assert at_user("  ABC123  ") == '<qqbot-at-user id="ABC123" />'


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_at_user_rejects_empty(bad):
    with pytest.raises(ValueError, match="member_openid"):
        at_user(bad)


@pytest.mark.parametrize("bad", ['A"B', "A<b", "A>b"])
def test_at_user_rejects_quote_and_angle_brackets(bad):
    """带引号/尖括号的 openid 会截断属性或提前闭标签，拼出来的消息是坏的 —— 本地拦住。"""
    with pytest.raises(ValueError, match="非法字符"):
        at_user(bad)


def test_at_everyone_is_literal_tag():
    assert AT_EVERYONE == "<qqbot-at-everyone />"


def test_tags_not_matched_by_mention_strip_regex():
    """dispatcher 的 @ 段正则只认 `<@openid>`；新标签必须**原样保留**在正文里。

    否则插件拼好的标签会在分发时被当成旧的 @ 段剥掉，消息里就什么都不剩了。
    """
    from qqbot.framework.dispatcher import _MENTION_TOKEN

    for tag in (at_user("ABC123"), AT_EVERYONE, cmd_input("购买 10 灵草")):
        assert _MENTION_TOKEN.search(tag) is None


# ---------- 指令文字链 cmd_input（群聊可用，仅 markdown 消息生效） ----------

def test_cmd_input_builds_official_tag():
    """官方格式 `<qqbot-cmd-input text="..." />`，属性值 urlencode（`%20` 不是 `+`）。

    这里写死编码结果而不是拿 quote() 对照 —— 对照是自证，钉不住「用 %20 还是 +」
    这个真正的选择点（`+` 在非 form 语义的解码器下会原样显示成 `购买+10+灵草`）。
    """
    assert cmd_input("购买 10 灵草") == (
        '<qqbot-cmd-input text="%E8%B4%AD%E4%B9%B0%2010%20%E7%81%B5%E8%8D%89" />'
    )


def test_cmd_input_show_and_reference():
    tag = cmd_input("购买 10 灵草", show="买 10 个", reference=True)
    assert tag == (
        '<qqbot-cmd-input text="%E8%B4%AD%E4%B9%B0%2010%20%E7%81%B5%E8%8D%89"'
        ' show="%E4%B9%B0%2010%20%E4%B8%AA" reference="true" />'
    )


def test_cmd_input_omits_optional_attributes_by_default():
    """不传 show / reference 时两个属性都不输出 —— 交给平台默认（show 取 text）。"""
    tag = cmd_input("签到")
    assert "show=" not in tag
    assert "reference=" not in tag


def test_cmd_input_reference_false_omits_attribute():
    """显式传 False 也不输出：官方默认就是 false，少一个字段少一处漂移。"""
    assert "reference=" not in cmd_input("签到", reference=False)


@pytest.mark.parametrize("blank", ["", "   "])
def test_cmd_input_blank_show_falls_back_to_default(blank):
    """show 给空白等价于「没给」，不是错误：平台会退回用 text 展示。"""
    assert "show=" not in cmd_input("签到", show=blank)


def test_cmd_input_encodes_chars_that_would_break_the_tag():
    """`"` / `<` / `>` / `&` 必须被编码 —— 裸引号会截断属性，裸 `&` 会被当实体分隔。

    这是 cmd_input 不需要像 at_user() 那样查 _FORBIDDEN_CHARS 的原因：urlencode
    已经把危险字符全转义了。
    """
    tag = cmd_input('a"b<c>d&e')
    inner = tag[len('<qqbot-cmd-input text="'):-len('" />')]
    for ch in ('"', "<", ">", "&", " "):
        assert ch not in inner
    assert "%22" in inner and "%3C" in inner and "%26" in inner


def test_cmd_input_keeps_slash_readable():
    """`/` 不编码（quote 的默认 safe）：不影响标签边界，人看标签时还能认出是条指令。"""
    tag = cmd_input("/签到")
    assert tag.startswith('<qqbot-cmd-input text="/')
    assert "%2F" not in tag


def test_cmd_input_boundary_length():
    """官方上限 100 字符（按原文计）：100 通过，101 拒绝。"""
    assert "text=" in cmd_input("x" * 100)
    with pytest.raises(ValueError, match="超长"):
        cmd_input("x" * 101)
    with pytest.raises(ValueError, match="超长"):
        cmd_input("x", show="y" * 101)


@pytest.mark.parametrize("bad", ["", "   ", None])
def test_cmd_input_rejects_empty_text(bad):
    with pytest.raises(ValueError, match="不能为空|需要 text"):
        cmd_input(bad)


def test_cmd_input_length_is_counted_before_encoding():
    """长度按 urlencode 前的原文计：100 个中文（编码后 900 字符）必须通过。

    若按编码后长度算，任何中文字符串都会被误判超长 —— 这是本地校验最容易写反的地方。
    """
    tag = cmd_input("中" * 100)
    assert len(tag) > 900
