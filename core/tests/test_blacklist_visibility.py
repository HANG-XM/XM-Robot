"""黑名单消息的可见性：入库打标记、只发 message.blocked、插件永远收不到。

背景（0.3.24）：命中的消息以前是**整条丢弃**——不写库、不进总线，消息流里
一片死寂。用户只看到「机器人明明在线，却一句话都不回」，分不清是被拉黑了
还是框架挂了。现在改成「入库但不处理」：

  · 写 messages.blocked = 1：消息流照常显示，前端画成虚线「已拉黑 · 未处理」
  · 事件只发 message.blocked（前端推送订阅）：
    message.received（ai_reply 等插件订阅）一条都不发，AI 不会回黑名单用户
  · 不建回复上下文、不匹配命令（command_stats 里不留痕）

这组测试钉的就是这三条，尤其是「不要顺手把黑名单消息转发到 message.received」
——那会让 AI 乖乖回复一个被拉黑的人，且没有任何报错。
"""

import asyncio
from types import SimpleNamespace

import pytest
from sqlmodel import select

from qqbot.api.routes_messages import _message_item, recent_messages
from qqbot.api.server import WS_TOPICS
from qqbot.config import NoPrefixConfig, Settings
from qqbot.framework.blacklist import Blacklist
from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.normalizer import EventNormalizer
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models


@pytest.fixture
def db(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    yield
    storage_db._engine = before


class _FakeSender:
    """只记调用：黑名单首次提醒走它，不关心真实 HTTP。"""

    def __init__(self):
        self.replies: list[str] = []

    async def reply(self, event, text, **kwargs) -> None:
        self.replies.append(text)


def _make(tmp_path, blacklist=None, sender=None):
    bus = EventBus()
    framework = SimpleNamespace(bus=bus, sender=sender)
    plugins = tmp_path / "plugins"
    plugins.mkdir(exist_ok=True)
    manager = PluginManager(str(plugins), framework=framework)
    dispatcher = Dispatcher(
        bus,
        SimpleNamespace(create_context=lambda *a, **k: None),
        plugin_manager=manager,
        settings=Settings(command_prefix="/", superusers=[], no_prefix=NoPrefixConfig()),
        blacklist=blacklist,
    )
    dispatcher.framework = framework
    return dispatcher, bus


def _group_msg(content: str = "/签到", uid: str = "U1", gid: str = "G1"):
    msg = SimpleNamespace(
        author=SimpleNamespace(member_openid=uid),
        group_openid=gid,
        id=f"M-{uid}-{content}",
        event_id=f"E-{uid}",
        content=content,
        timestamp=None,
        attachments=None,
        mentions=None,
        raw={"author": {"member_openid": uid}},
    )
    return EventNormalizer.from_group(msg)


def _subscribe(bus: EventBus) -> dict[str, list]:
    seen: dict[str, list] = {"received": [], "blocked": []}

    async def on_received(event) -> None:
        seen["received"].append(event)

    async def on_blocked(event) -> None:
        seen["blocked"].append(event)

    bus.subscribe("message.received", on_received)
    bus.subscribe("message.blocked", on_blocked)
    return seen


def _rows() -> list[storage_models.Message]:
    with storage_db.get_session() as session:
        return list(session.exec(select(storage_models.Message)).all())


# ---------- 落库 ----------


def test_blocked_message_is_stored_with_flag(db, tmp_path):
    """命中的消息必须留一行、且 blocked=1——消息流要有东西可画。"""
    bl = Blacklist(storage_db)
    bl.add("U1")
    dispatcher, _ = _make(tmp_path, blacklist=bl, sender=_FakeSender())

    result = asyncio.run(dispatcher.dispatch(_group_msg(content="帮我刷屏")))

    rows = _rows()
    assert len(rows) == 1, "黑名单消息被丢掉了，消息流里会完全看不到"
    assert rows[0].blocked == 1
    assert rows[0].content == "帮我刷屏"
    assert result.error and "已拉黑" in result.error


def test_normal_message_is_not_flagged(db, tmp_path):
    """没拉黑的消息 blocked=0，别把整个消息流都画成虚线。"""
    bl = Blacklist(storage_db)  # 空名单
    dispatcher, _ = _make(tmp_path, blacklist=bl, sender=_FakeSender())

    asyncio.run(dispatcher.dispatch(_group_msg(content="正常消息")))

    rows = _rows()
    assert len(rows) == 1
    assert rows[0].blocked == 0


def test_no_blacklist_configured_still_stores(db, tmp_path):
    """黑名单没注入（纯核心模式）时行为不变：正常入库、blocked=0。"""
    dispatcher, _ = _make(tmp_path, blacklist=None, sender=_FakeSender())

    asyncio.run(dispatcher.dispatch(_group_msg(content="正常消息")))

    assert _rows()[0].blocked == 0


# ---------- 总线隔离（最容易被改坏的一条） ----------


def test_blocked_message_never_reaches_plugin_bus(db, tmp_path):
    """黑名单消息只能发 message.blocked，不能出现在 message.received。

    一旦有人图省事把两条主题合并，ai_reply 会立刻开始回复被拉黑的人，
    而且表面上一切正常（发送成功、无异常日志）。
    """
    bl = Blacklist(storage_db)
    bl.add("U1")
    dispatcher, bus = _make(tmp_path, blacklist=bl, sender=_FakeSender())
    seen = _subscribe(bus)

    asyncio.run(dispatcher.dispatch(_group_msg(content="/签到")))

    assert len(seen["blocked"]) == 1, "前端收不到 message.blocked，实时流里不会有这条"
    assert seen["blocked"][0].blocked is True
    assert seen["blocked"][0].to_payload()["blocked"] is True
    assert seen["received"] == [], "黑名单消息漏进了插件总线，AI 会回复拉黑用户"


def test_blocked_message_does_not_touch_command_stats(db, tmp_path):
    """不匹配命令：command_stats 里不该出现被拦下的「/签到」。"""
    bl = Blacklist(storage_db)
    bl.add("U1")
    dispatcher, _ = _make(tmp_path, blacklist=bl, sender=_FakeSender())

    asyncio.run(dispatcher.dispatch(_group_msg(content="/签到")))

    with storage_db.get_session() as session:
        assert list(session.exec(select(storage_models.CommandStat)).all()) == []


def test_group_level_block_also_flags(db, tmp_path):
    """拉黑的是群（而不是人）：整群的消息都该标成已拉黑。"""
    bl = Blacklist(storage_db)
    bl.add("G-BAD")
    dispatcher, bus = _make(tmp_path, blacklist=bl, sender=_FakeSender())
    seen = _subscribe(bus)

    asyncio.run(dispatcher.dispatch(_group_msg(uid="U9", gid="G-BAD")))

    assert _rows()[0].blocked == 1
    assert len(seen["blocked"]) == 1 and seen["received"] == []


# ---------- 首次提醒仍然只发一次 ----------


def test_first_hit_notifies_only_once(db, tmp_path):
    """提醒是「首次命中」的一次性动作，第二条不该再提醒（否则等于帮对方刷屏）。"""
    sender = _FakeSender()
    bl = Blacklist(storage_db)
    bl.add("U1")
    dispatcher, _ = _make(tmp_path, blacklist=bl, sender=sender)

    asyncio.run(dispatcher.dispatch(_group_msg(content="第一条")))
    asyncio.run(dispatcher.dispatch(_group_msg(content="第二条")))

    assert len(sender.replies) == 1, f"提醒发了 {len(sender.replies)} 次"
    assert "拉黑" in sender.replies[0]
    assert len(_rows()) == 2, "两条都要入库，只有提醒是一次性的"


# ---------- API 出口 ----------


def test_api_exposes_blocked_flag(db):
    """历史检索 / 实时回填都要带 blocked —— 前端靠它决定画不画虚线。"""
    with storage_db.get_session() as session:
        session.add(storage_models.Message(content="被拦的", blocked=1, timestamp=100))
        session.add(storage_models.Message(content="正常的", blocked=0, timestamp=200))
        session.commit()

    recent = asyncio.run(recent_messages(limit=10))["messages"]
    # 用 is True / is False 而不是 ==：bool(1) 与裸 1 在 == 下等价，
    # 但前端拿到数字 1 也能用，拿到字符串 "1" 或 None 就会判错——这里钉的是布尔类型。
    assert recent[0]["blocked"] is True
    assert recent[1]["blocked"] is False


# ---------- 接线（漏一处 = 前端永远收不到实时流） ----------


def test_ws_subscribes_blocked_topic():
    """前端推送订阅表里必须有 message.blocked，否则只有刷新后才看得到。"""
    assert "message.blocked" in WS_TOPICS


# ---------- 老库迁移 ----------


def test_old_db_gets_blocked_column(tmp_path):
    """0.3.24 之前的库没有 blocked 列：打开时自动补上，历史行保持 NULL 且不丢。

    手写旧建表语句走真实 ALTER TABLE 路径（用 SQLModel 建表会直接带上 blocked，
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
        "created_at INTEGER, direction VARCHAR, media TEXT)"
    )
    con.execute(
        "INSERT INTO messages (content, message_type, timestamp, direction) "
        "VALUES ('历史消息', 0, 100, 'in')"
    )
    con.commit()
    con.close()

    before = storage_db._engine
    try:
        engine = init_db(path)
        with engine.connect() as conn:
            columns = {row[1] for row in conn.execute(text("PRAGMA table_info(messages)"))}
        assert "blocked" in columns, "老库没有自动补上 blocked 列"

        with storage_db.get_session() as session:
            rows = list(session.exec(select(storage_models.Message)).all())
        assert len(rows) == 1 and rows[0].content == "历史消息"
        assert rows[0].blocked is None, "历史行没被拦过，必须是 NULL（不是 0 也不是 1）"
        assert _message_item(rows[0])["blocked"] is False
    finally:
        storage_db._engine = before
