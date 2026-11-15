"""附件（media）列：JSON 往返、脏数据兜底、API 出口形状。

背景：平台把图片/文件放在消息对象的 `attachments` 里，正文 `content` 往往是空串。
0.3.22 之前 messages 表没有 media 列，这类消息在消息流里就是**一个空气泡** ——
库里 2.7 万条空 content 的行基本都是这么来的。

这里只测「存取正确 + 坏数据不炸」，不测前端渲染：
`content_type`/`width`/`height` 三选一的图片判定在 MessageBubble.vue 里，
属于界面逻辑，用假数据造不出真实客户端行为。
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlmodel import select

from qqbot.api.routes_messages import _message_item, recent_messages, search_messages
from qqbot.config import NoPrefixConfig, Settings
from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.normalizer import EventNormalizer, dump_media, load_media
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

IMG = {
    "content_type": "image/png",
    "url": "https://example.com/a.png",
    "width": 800,
    "height": 600,
    "size": 12345,
}


@pytest.fixture
def db(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    yield
    storage_db._engine = before


def _insert(**kw) -> storage_models.Message:
    with storage_db.get_session() as session:
        m = storage_models.Message(**kw)
        session.add(m)
        session.commit()
        session.refresh(m)
        return m


def _search(**kw) -> dict:
    args = dict(
        page=1,
        page_size=50,
        direction=None,
        user_openid=None,
        group_openid=None,
        keyword=None,
        start_ts=None,
        end_ts=None,
        order="desc",
    )
    args.update(kw)
    return asyncio.run(search_messages(**args))


# ---------- 序列化 ----------


def test_dump_media_none_and_empty():
    assert dump_media(None) is None
    assert dump_media([]) is None, "空列表等同于无附件，不该写 '[]' 进库"


def test_dump_media_drops_none_fields():
    """平台对同一条消息的不同附件给的字段并不齐，None 不该变成 null 占位。"""
    raw = dump_media([{"url": "u", "filename": "a.png", "width": None, "size": None}])
    assert json.loads(raw) == [{"url": "u", "filename": "a.png"}]


def test_dump_media_keeps_chinese_filename():
    raw = dump_media([{"filename": "账单 2026.png"}])
    assert "账单 2026.png" in raw, "ensure_ascii=False：中文文件名不该变成 \\uXXXX"


def test_media_roundtrip():
    media = [IMG, {"url": "https://example.com/f.pdf", "filename": "说明.pdf", "size": 99}]
    assert load_media(dump_media(media)) == media


# ---------- 脏数据兜底 ----------


@pytest.mark.parametrize(
    "raw",
    [None, "", "{半截 JSON", '{"a": 1}', "123", '"字符串"'],
)
def test_load_media_bad_input_returns_none(raw):
    """一条附件坏掉不该让整条消息渲染失败，读侧统一退回 None。"""
    assert load_media(raw) is None


# ---------- API 出口 ----------


def test_message_item_exposes_parsed_media(db):
    m = _insert(content="", media=dump_media([IMG]), message_type=0, timestamp=100)
    item = _message_item(m)
    assert item["media"] == [IMG]


def test_search_returns_media_for_attachment_rows(db):
    _insert(content="", media=dump_media([IMG]), timestamp=100)
    _insert(content="纯文本", timestamp=200)
    items = _search(order="asc")["items"]
    assert items[0]["media"] == [IMG]
    assert items[1]["media"] is None


def test_recent_returns_media(db):
    _insert(content="", media=dump_media([IMG]), timestamp=100)
    r = asyncio.run(recent_messages(limit=10))
    assert r["messages"][0]["media"] == [IMG]


def test_broken_media_in_db_does_not_break_api(db):
    """老库/写库中断可能留下半截 JSON：接口要照常返回，media 为 None。"""
    _insert(content="有正文", media="{坏掉的", timestamp=100)
    r = asyncio.run(recent_messages(limit=10))
    assert r["messages"][0]["content"] == "有正文"
    assert r["messages"][0]["media"] is None


# ---------- 老库迁移 ----------


def test_old_db_gets_media_column(tmp_path):
    """0.3.22 之前的库没有 media 列：打开时必须自动补列，历史行保持 NULL 且不丢。

    这条走真实迁移路径（`_ensure_message_columns` 的 ALTER TABLE）——
    建表语句刻意手写旧结构，不能用 SQLModel 建（那样会直接带上 media，
    等于什么都没测）。
    """
    import sqlite3

    from sqlalchemy import text

    from qqbot.storage.db import init_db

    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE messages ("
        "id INTEGER PRIMARY KEY, msg_id VARCHAR, event_type VARCHAR, user_openid VARCHAR, "
        "group_openid VARCHAR, content VARCHAR, message_type INTEGER, timestamp INTEGER, "
        "created_at INTEGER, direction VARCHAR)"
    )
    con.execute(
        "INSERT INTO messages (content, message_type, timestamp, direction) "
        "VALUES ('老消息', 0, 100, 'in')"
    )
    con.commit()
    con.close()

    before = storage_db._engine
    try:
        engine = init_db(path)
        with engine.connect() as conn:
            columns = {row[1] for row in conn.execute(text("PRAGMA table_info(messages)"))}
        assert "media" in columns, "老库没有自动补上 media 列"

        with storage_db.get_session() as session:
            rows = list(session.exec(select(storage_models.Message)).all())
        assert len(rows) == 1, "补列不该动到已有行"
        assert rows[0].content == "老消息"
        assert rows[0].media is None, "历史行没有附件，必须是 NULL（不是空串）"
    finally:
        storage_db._engine = before


# ---------- 入站写库（真实 dispatcher 路径） ----------


def test_inbound_attachments_are_persisted(db, tmp_path):
    """附件必须真的落到 messages.media —— 这条链路 0.3.22 之前完全不存在。

    平台把图片放在 attachments 里、正文 content 是空串，只存 content 就会在
    消息流里留下一个空气泡。这里走真实的 EventNormalizer + Dispatcher，
    不 mock 写库（写库失败会被 dispatcher 的兜底吞掉，mock 掉就什么都测不到了）。
    """
    bus = EventBus()
    framework = SimpleNamespace(bus=bus)
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    manager = PluginManager(str(plugins), framework=framework)
    dispatcher = Dispatcher(
        bus,
        SimpleNamespace(create_context=lambda *a, **k: None),
        plugin_manager=manager,
        settings=Settings(command_prefix="/", superusers=[], no_prefix=NoPrefixConfig()),
    )
    dispatcher.framework = framework

    attachment = SimpleNamespace(
        content_type="image/png",
        url="https://example.com/a.png",
        filename="a.png",
        width=800,
        height=600,
        size=12345,
    )
    msg = SimpleNamespace(
        author=SimpleNamespace(member_openid="U1"),
        group_openid="G1",
        id="M-1",
        event_id="E-1",
        content="",
        timestamp=None,
        attachments=[attachment],
        mentions=None,
        raw={"author": {"member_openid": "U1"}},
    )
    asyncio.run(dispatcher.dispatch(EventNormalizer.from_group(msg)))

    with storage_db.get_session() as session:
        rows = list(session.exec(select(storage_models.Message)).all())
    assert len(rows) == 1
    assert json.loads(rows[0].media) == [
        {
            "content_type": "image/png",
            "url": "https://example.com/a.png",
            "filename": "a.png",
            "width": 800,
            "height": 600,
            "size": 12345,
        }
    ]


def test_inbound_text_message_has_null_media(db, tmp_path):
    """纯文本消息不该写 '[]'：NULL 才是「没有附件」，空数组会让读侧多一种分支。"""
    bus = EventBus()
    framework = SimpleNamespace(bus=bus)
    plugins = tmp_path / "plugins"
    plugins.mkdir()
    manager = PluginManager(str(plugins), framework=framework)
    dispatcher = Dispatcher(
        bus,
        SimpleNamespace(create_context=lambda *a, **k: None),
        plugin_manager=manager,
        settings=Settings(command_prefix="/", superusers=[], no_prefix=NoPrefixConfig()),
    )
    dispatcher.framework = framework

    msg = SimpleNamespace(
        author=SimpleNamespace(member_openid="U1"),
        group_openid="G1",
        id="M-2",
        event_id="E-2",
        content="纯文本",
        timestamp=None,
        attachments=None,
        mentions=None,
        raw={"author": {"member_openid": "U1"}},
    )
    asyncio.run(dispatcher.dispatch(EventNormalizer.from_group(msg)))

    with storage_db.get_session() as session:
        rows = list(session.exec(select(storage_models.Message)).all())
    assert len(rows) == 1
    assert rows[0].media is None
