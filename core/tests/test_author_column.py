"""messages.author 列（0.3.28）：入库、读出、护栏。

官方 20261116 起事件 author 携带昵称/头像（member_nickname 等）。决定**整存
author 字典**（dump_author 不裁剪）：官方持续加字段，白名单会漏、前端就显示
不出。老行 NULL = 入库时还没采集，前端退 openid 截断显示。

钉住的护栏：_record_sent 的出站行字段集合必须与表列完全相等（author 显式 None）。
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlmodel import select

from qqbot.framework.normalizer import MessageEvent, dump_author, load_author
from qqbot.framework.sender import MessageSender
from qqbot.framework.reply_manager import ReplyManager
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models


# ---------- dump / load ----------

def test_dump_author_roundtrip():
    raw = {"member_openid": "U1", "member_nickname": "小明", "avatar_url": "https://a/x.png"}
    text = dump_author(raw)
    assert text is not None
    assert load_author(text) == raw


def test_dump_author_drops_none_values():
    text = dump_author({"member_openid": "U1", "username": None})
    assert json.loads(text) == {"member_openid": "U1"}


def test_dump_author_empty_is_none():
    assert dump_author(None) is None
    assert dump_author({}) is None
    assert load_author(None) is None
    assert load_author("") is None
    assert load_author("not-json") is None  # 半截数据不让整条消息崩


# ---------- 入库：_store_inbound 写 author ----------

@pytest.fixture()
def probe_db(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    yield
    storage_db._engine = before


def _make_dispatcher_with_real_db(monkeypatch):
    """构造最小 dispatcher（只测 _store_inbound 的落库行为）。"""
    from qqbot.framework.dispatcher import Dispatcher

    d = Dispatcher.__new__(Dispatcher)
    return d


def test_store_inbound_writes_author(probe_db):
    d = _make_dispatcher_with_real_db(None)
    ev = MessageEvent(
        id="e1", event_type="GROUP_AT_MESSAGE_CREATE", timestamp=1_700_000_000,
        user_openid="U1", group_openid="G1", msg_id="M1", content="hi",
        message_scene="group",
        author={"member_openid": "U1", "member_nickname": "小明", "avatar_url": "https://a/x.png"},
    )
    d._store_inbound(ev)
    with storage_db.get_session() as s:
        row = s.exec(select(storage_models.Message)).one()
    assert row.author is not None
    a = load_author(row.author)
    assert a["member_nickname"] == "小明"
    assert a["avatar_url"] == "https://a/x.png"


def test_store_inbound_without_author_writes_null(probe_db):
    d = _make_dispatcher_with_real_db(None)
    ev = MessageEvent(
        id="e2", event_type="GROUP_AT_MESSAGE_CREATE", timestamp=1_700_000_000,
        user_openid="U1", group_openid="G1", msg_id="M2", content="hi",
        message_scene="group", author=None,
    )
    d._store_inbound(ev)
    with storage_db.get_session() as s:
        row = s.exec(select(storage_models.Message)).one()
    assert row.author is None


# ---------- 出站：_record_sent 显式 None（字段集合护栏的另一半） ----------

def test_outbound_row_author_is_explicit_none(probe_db):
    class FakeApi:
        async def post_group_message(self, **kw):
            return {"id": "OK"}

    rm = ReplyManager()
    rm.create_context("M-OUT", "GROUP_AT_MESSAGE_CREATE", "group")
    sender = MessageSender(api=FakeApi(), reply_manager=rm)
    ev = SimpleNamespace(
        msg_id="M-OUT", event_id=None, group_openid="G1", user_openid="U1",
        message_scene="group", event_type="GROUP_AT_MESSAGE_CREATE",
        author={"member_openid": "U1"},
    )
    asyncio.run(sender.reply(ev, "群内回复"))
    with storage_db.get_session() as s:
        row = s.exec(
            select(storage_models.Message).where(storage_models.Message.direction == "out")
        ).one()
    assert row.author is None  # 出站行不写作者（但列必须显式出现，见护栏测试）
    # 出站行的字段集合与表列完全相等 —— 既有护栏测试覆盖形状，这里补语义


# ---------- API：_message_item 输出 author ----------

def test_message_item_outputs_author(probe_db):
    from qqbot.api.routes_messages import _message_item

    row = storage_models.Message(
        msg_id="M3", event_type="GROUP_AT_MESSAGE_CREATE", user_openid="U1",
        group_openid="G1", content="hi", message_type=0, direction="in",
        timestamp=1_700_000_000,
        author=dump_author({"member_nickname": "小明"}),
    )
    item = _message_item(row)
    assert item["author"] == {"member_nickname": "小明"}

    old = storage_models.Message(
        msg_id="M4", event_type="GROUP_AT_MESSAGE_CREATE", user_openid="U1",
        group_openid="G1", content="hi", message_type=0, direction="in",
        timestamp=1_700_000_000, author=None,  # 老行
    )
    assert _message_item(old)["author"] is None
