"""Markdown 的 `force_verify_image_resource` 透传（官方 20260810 新增）。

官方原文：「是否校验图片转存结果,当为true时,如果出现图片转存失败,则会返回错误,
消息不会发送。默认为false」。

默认行为是**静默图裂**：正文里的图片链接挂了，平台照常把消息发出去，调用方拿不到
任何错误码。这个开关是唯一的感知手段，所以两个方向都要钉住：

- 开了 → 请求体 markdown 对象里必须有 `force_verify_image_resource: true`
  （字段名写错、塞到顶层而不是 markdown 对象里，都是「传了但平台收不到」）；
- 没开 → 该字段**不出现**（官方默认 false，显式传 false 与不传等价，少一处漂移）。
"""

import asyncio
from types import SimpleNamespace

import pytest

from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.sender import MessageSender
from qqbot.storage import db as storage_db


@pytest.fixture
def probe_db(tmp_path):
    storage_db.init_db(tmp_path / "probe.db")


class RecordingApi:
    """记录 SDK 快路径收到的 kwargs（markdown 消息走快路径，不经过 Route 旁路）。"""

    def __init__(self):
        self.calls: list[dict] = []

    async def post_group_message(self, **kw):
        self.calls.append(kw)
        return {"id": "M-OK"}

    async def post_c2c_message(self, **kw):
        self.calls.append(kw)
        return {"id": "M-OK"}


def _sender(event_type, scene):
    api = RecordingApi()
    rm = ReplyManager()
    rm.create_context("MSG1", event_type, scene)
    return MessageSender(api=api, reply_manager=rm), api


def _group_event():
    return SimpleNamespace(
        msg_id="MSG1", event_id=None, group_openid="G1",
        user_openid="U1", message_scene="group", event_type="GROUP_AT_MESSAGE_CREATE",
    )


def _c2c_event():
    return SimpleNamespace(
        msg_id="MSG1", event_id=None, group_openid=None,
        user_openid="U1", message_scene="c2c", event_type="C2C_MESSAGE_CREATE",
    )


@pytest.mark.parametrize(
    "event_type,scene,event_factory",
    [
        ("GROUP_AT_MESSAGE_CREATE", "group", _group_event),
        ("C2C_MESSAGE_CREATE", "c2c", _c2c_event),
    ],
)
def test_force_verify_true_is_set_inside_markdown_object(
    probe_db, event_type, scene, event_factory
):
    """群聊与单聊两个发送接口都有这个参数，两条通道都要带上。"""
    sender, api = _sender(event_type, scene)
    asyncio.run(
        sender.reply_markdown(event_factory(), "![图](qqbot-media://x)", force_verify=True)
    )

    markdown = api.calls[0]["markdown"]
    assert markdown["content"] == "![图](qqbot-media://x)"
    # 官方 schema 里它在 MessageMarkdown 对象内，不是消息体顶层
    assert markdown["force_verify_image_resource"] is True


def test_force_verify_default_omits_field(probe_db):
    """默认不传该字段，交给平台默认（false = 图裂也照发）。"""
    sender, api = _sender("GROUP_AT_MESSAGE_CREATE", "group")
    asyncio.run(sender.reply_markdown(_group_event(), "## hi"))

    markdown = api.calls[0]["markdown"]
    assert markdown == {"content": "## hi"}
    assert "force_verify_image_resource" not in markdown
