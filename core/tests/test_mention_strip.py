"""@机器人 前缀剥离、机器人消息过滤、mentions 拆分。

背景（实测，不是推测）：开了「接收所有消息」的群里，平台**不剥** @机器人，
也**不推** GROUP_AT_MESSAGE_CREATE。真实到达的形态是
`content='<@4CAF…> /menu'`、`event_type=GROUP_MESSAGE_CREATE`，
所以 `parse()` 的 `startswith("/")` 为假，命令从未执行过。
"""

import asyncio
from types import SimpleNamespace

import pytest

from qqbot.config import NoPrefixConfig, Settings
from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.normalizer import EventNormalizer
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db

BOT = "4CAF125DA82FA9672D47A3C45BF95748"
HUMAN = "5AD88279EDE0A24C6E9F1B0A1B2C3D4E"


def _write_command_plugin(root):
    d = root / "cmdtaker"
    d.mkdir(parents=True, exist_ok=True)
    (d / "plugin.toml").write_text(
        '[plugin]\nname = "cmdtaker"\nversion = "1.0"\n', encoding="utf-8"
    )
    (d / "main.py").write_text(
        "from qqbot.plugin import Plugin, on_command\n\n\n"
        "class P(Plugin):\n"
        '    @on_command("menu")\n'
        "    async def menu(self, ctx):\n"
        "        ctx.framework.records.append({\n"
        '            "content": ctx.event.content,\n'
        '            "raw": ctx.raw_content,\n'
        '            "args": list(ctx.args),\n'
        '            "at_bot": ctx.event.at_bot,\n'
        '            "mentions": ctx.event.mentions,\n'
        "        })\n",
        encoding="utf-8",
    )
    return d


@pytest.fixture
def env(tmp_path):
    """真实 PluginManager + 真实 Dispatcher，只有框架门面是替身。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    records = []

    bus = EventBus()
    framework = SimpleNamespace(
        bus=bus,
        records=records,
        active_service=SimpleNamespace(),
        sender=SimpleNamespace(api=None),
        rich_media=None,
    )
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    _write_command_plugin(plugins_dir)

    manager = PluginManager(str(plugins_dir), framework=framework, watch_plugins=False)
    asyncio.run(manager.load_all())

    settings = Settings(command_prefix="/", no_prefix=NoPrefixConfig())
    reply_manager = SimpleNamespace(create_context=lambda *a, **k: None)
    dispatcher = Dispatcher(bus, reply_manager, plugin_manager=manager, settings=settings)
    dispatcher.framework = framework

    yield SimpleNamespace(
        manager=manager,
        dispatcher=dispatcher,
        bus=bus,
        records=records,
        framework=framework,
        plugins=plugins_dir,
        tmp=tmp_path,
    )
    storage_db._engine = before


@pytest.fixture
def env_no_prefix(env):
    """同一套组件，但 command_prefix 为空（验证 no_prefix 分支）。"""
    env.dispatcher.settings = Settings(
        command_prefix="",
        no_prefix=NoPrefixConfig(private=True, group_at=True, group_all=False),
    )
    return env


def _msg(content, *, mentions=None, author_bot=None, msg_id="MSG1", group="G1"):
    """构造一条「全量事件」的 botpy 消息替身（raw 带 author，供 author.bot 判定）。"""
    author = {"member_openid": "SENDER"}
    if author_bot is not None:
        author["bot"] = author_bot
    return SimpleNamespace(
        author=SimpleNamespace(member_openid="SENDER"),
        group_openid=group,
        id=msg_id,
        event_id="EVT-" + msg_id,
        content=content,
        timestamp=None,
        attachments=None,
        mentions=mentions,
        raw={"author": author},
    )


def _at(oid, bot=None):
    """mentions 里的一个 User 项；bot 不给/None 表示「平台没下发该字段」。"""
    return SimpleNamespace(member_openid=oid, bot=bot)


# ---------- 主路径：@机器人 命令现在能执行 ----------


def test_bot_mention_prefix_is_stripped(env):
    """`<@BOT> /menu`（mentions 不含机器人）→ 命令执行，插件看到 'menu'。"""
    event = EventNormalizer.from_group(_msg(f"<@{BOT}> /menu"))
    r = asyncio.run(env.dispatcher.dispatch(event))
    assert r.matched == "menu"
    assert env.records == [
        {"content": "menu", "raw": f"<@{BOT}> /menu", "args": [], "at_bot": True, "mentions": None}
    ]


def test_bot_mention_with_space_only(env):
    """`<@BOT>    /menu`（多个空格）也能剥。"""
    event = EventNormalizer.from_group(_msg(f"<@{BOT}>   /menu"))
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"


def test_bot_flag_in_mentions_is_recognised(env):
    """平台若在 mentions 里给 bot=True，也能识别（不依赖「不在 mentions」兜底）。"""
    event = EventNormalizer.from_group(
        _msg(f"<@{BOT}> /menu", mentions=[_at(BOT, bot=True)])
    )
    assert event.mentions is None           # 机器人不进 mentions 契约
    assert event.bot_mentions == [BOT]
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"


def test_bot_and_human_together_strip_whole_head(env):
    """`@机器人 @张三 /menu 10` → content='menu 10'，args=['10']，张三仍在 mentions。"""
    event = EventNormalizer.from_group(
        _msg(f"<@{BOT}> <@{HUMAN}> /menu 10", mentions=[_at(HUMAN)])
    )
    assert event.mentions == [HUMAN]
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"
    assert env.records[0]["content"] == "menu 10"
    assert env.records[0]["args"] == ["10"]
    assert env.records[0]["mentions"] == [HUMAN]


# ---------- 零误伤：@真人 不剥 ----------


def test_human_mention_is_not_stripped(env):
    """`@张三 /menu` → 不执行（@ 的人是真人，不是机器人）。"""
    event = EventNormalizer.from_group(
        _msg(f"<@{HUMAN}> /menu", mentions=[_at(HUMAN)])
    )
    r = asyncio.run(env.dispatcher.dispatch(event))
    assert r.matched is None
    assert env.records == []


def test_mention_in_middle_is_kept(env):
    """`/mute @某人 10` 的 @ 在正文里，不剥（否则 args 错位）。"""
    event = EventNormalizer.from_group(
        _msg(f"/menu <@{HUMAN}> 10", mentions=[_at(HUMAN)])
    )
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"
    assert env.records[0]["content"] == "menu <@%s> 10" % HUMAN
    assert env.records[0]["args"] == [f"<@{HUMAN}>", "10"]


# ---------- 老路径：GROUP_AT 不受影响 ----------


def test_group_at_event_still_works(env):
    """平台已剥好 @ 的老路径（GROUP_AT）照常执行，且 at_bot=True。"""
    event = EventNormalizer.from_group_at(_msg("/menu"))
    assert event.at_bot is False            # 归一化不猜，由 dispatch 判定
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"
    assert env.records[0]["content"] == "menu"
    assert env.records[0]["at_bot"] is True


# ---------- 机器人消息整条丢弃 ----------


def test_bot_author_message_dropped(env):
    """另一个机器人发的 `/menu`：不执行、不发总线。"""
    received = []

    async def on_message(ev):
        received.append(ev)

    env.bus.subscribe("message.received", on_message)
    event = EventNormalizer.from_group(_msg("/menu", author_bot=True))
    r = asyncio.run(env.dispatcher.dispatch(event))
    assert r.matched is None
    assert env.records == []
    assert received == []


def test_human_author_message_not_dropped(env):
    """author.bot 缺失（平台没下发）时不能被误丢。"""
    event = EventNormalizer.from_group(_msg("/menu"))
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"


# ---------- no_prefix 分支（前缀为空的配置） ----------


def test_no_prefix_at_bot_works(env_no_prefix):
    """无前缀 + @机器人 → group_at 生效（旧实现只看 event_type，永远为假）。"""
    event = EventNormalizer.from_group(_msg(f"<@{BOT}> menu"))
    assert asyncio.run(env_no_prefix.dispatcher.dispatch(event)).matched == "menu"


def test_no_prefix_bare_text_blocked(env_no_prefix):
    """无前缀 + 不 @ + group_all=false → 不执行（配置语义不变）。"""
    event = EventNormalizer.from_group(_msg("menu"))
    assert asyncio.run(env_no_prefix.dispatcher.dispatch(event)).matched is None


def test_no_prefix_group_all_enabled(env_no_prefix):
    """group_all=true 时裸文本可执行。"""
    env_no_prefix.dispatcher.settings.no_prefix.group_all = True
    event = EventNormalizer.from_group(_msg("menu"))
    assert asyncio.run(env_no_prefix.dispatcher.dispatch(event)).matched == "menu"


# ---------- 写库与总线仍是原文 ----------


def test_bus_and_db_keep_original_content(env):
    """命令路径只改下发给插件的副本；总线和 messages 表仍是平台原文。"""
    received = []

    async def on_message(ev):
        received.append(ev)

    env.bus.subscribe("message.received", on_message)
    raw = f"<@{BOT}> /menu"
    asyncio.run(env.dispatcher.dispatch(EventNormalizer.from_group(_msg(raw))))

    assert [e.content for e in received] == [raw]
    assert received[0].at_bot is True       # at_bot 有值，content 不变

    import sqlite3

    con = sqlite3.connect(str(env.tmp / "probe.db"))
    try:
        rows = con.execute("select content from messages").fetchall()
    finally:
        con.close()
    assert rows == [(raw,)]


# ---------- mentions 拆分 ----------


def test_mentions_excludes_bots():
    event = EventNormalizer.from_group(
        _msg("hi", mentions=[_at(HUMAN), _at(BOT, bot=True)])
    )
    assert event.mentions == [HUMAN]
    assert event.bot_mentions == [BOT]


def test_mentions_without_bot_field_defaults_to_human():
    """平台不下发 bot 字段时按人类处理（保守，不误剥）。"""
    event = EventNormalizer.from_group(_msg("hi", mentions=[_at(HUMAN)]))
    assert event.mentions == [HUMAN]
    assert event.bot_mentions is None


def test_to_payload_carries_new_fields():
    event = EventNormalizer.from_group(
        _msg("hi", mentions=[_at(HUMAN), _at(BOT, bot=True)])
    )
    p = event.to_payload()
    assert p["mentions"] == [HUMAN]
    assert p["bot_mentions"] == [BOT]
    assert p["at_bot"] is False
