"""Markdown 内嵌标签构造（@用户 / @全部成员）。

官方「文本交互」页（2026-10-26）把旧写法 `<@userid>` / `@everyone` 标为即将弃用，
新标签是 `<qqbot-at-user id="..." />` 与 `<qqbot-at-everyone />`。

这里**只测构造与校验**，不测它能不能发出去 —— 标签是否生效取决于平台（群聊 @用户
仅 markdown 支持、@全体需要机器人是群管理员且每群每天 1 次），本地无法验证。
"""

import pytest

from qqbot.framework.text_tags import AT_EVERYONE, at_user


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

    for tag in (at_user("ABC123"), AT_EVERYONE):
        assert _MENTION_TOKEN.search(tag) is None
