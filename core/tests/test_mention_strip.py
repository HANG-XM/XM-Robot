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


# ---------- 文本零 @：@真人 的段也剥，命令是否执行由 group_at/group_all 分链决定 ----------


def test_human_mention_text_stripped(env):
    """`@张三 /menu` → 文本剥成 '/menu'，at_bot=False；本 env 配了前缀 → 命令执行。

    旧契约（0.3.6「零误伤」）已废：没 @ 机器人也剥，at_bot=False 落进
    _should_match_command 的 group_all 分支——group_at 语义由分链天然保住。
    """
    event = EventNormalizer.from_group(
        _msg(f"<@{HUMAN}> /menu", mentions=[_at(HUMAN)])
    )
    r = asyncio.run(env.dispatcher.dispatch(event))
    assert r.matched == "menu"
    assert env.records[0]["content"] == "menu"   # 文本零 @
    assert env.records[0]["at_bot"] is False
    assert env.records[0]["mentions"] == [HUMAN]  # 目标来源不受影响


def test_mention_in_middle_is_deleted(env):
    """`/menu @张三 10` 的中段 @ 也删：content='menu 10'，args=['10']，张三仍在 mentions。

    目标一律走 mentions（util.resolve），args 里不再有 <@openid> 死文本。
    """
    event = EventNormalizer.from_group(
        _msg(f"/menu <@{HUMAN}> 10", mentions=[_at(HUMAN)])
    )
    assert asyncio.run(env.dispatcher.dispatch(event)).matched == "menu"
    assert env.records[0]["content"] == "menu 10"
    assert env.records[0]["args"] == ["10"]
    assert env.records[0]["mentions"] == [HUMAN]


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


def test_no_prefix_slash_command_works(env_no_prefix):
    """无前缀 + @机器人 + `/menu`（带斜杠）→ 命令执行，插件看到纯命令体。

    2026-10-23 真机回归：/签到 双重静默——no_prefix 模式下 parse 把「/签到」
    整个当命令名，注册表里没有；总线又没人剥斜杠，ai_reply 按 / 开头忽略。
    修复：/ 作为兜底前缀，命令匹配与总线剥前缀都认它。
    """
    event = EventNormalizer.from_group(_msg(f"<@{BOT}> /menu"))
    r = asyncio.run(env_no_prefix.dispatcher.dispatch(event))
    assert r.matched == "menu"
    assert env_no_prefix.records[0]["content"] == "menu"
    assert env_no_prefix.records[0]["args"] == []


def test_no_prefix_slash_unknown_not_matched(env_no_prefix):
    """无前缀 + `/乱打的`（未注册命令）→ 不执行，留给总线上的兜底插件。"""
    event = EventNormalizer.from_group(_msg(f"<@{BOT}> /乱打的"))
    r = asyncio.run(env_no_prefix.dispatcher.dispatch(event))
    assert r.matched is None
    assert env_no_prefix.records == []


def test_no_prefix_bare_text_blocked(env_no_prefix):
    """无前缀 + 不 @ + group_all=false → 不执行（配置语义不变）。"""
    event = EventNormalizer.from_group(_msg("menu"))
    assert asyncio.run(env_no_prefix.dispatcher.dispatch(event)).matched is None


def test_no_prefix_group_all_enabled(env_no_prefix):
    """group_all=true 时裸文本可执行。"""
    env_no_prefix.dispatcher.settings.no_prefix.group_all = True
    event = EventNormalizer.from_group(_msg("menu"))
    assert asyncio.run(env_no_prefix.dispatcher.dispatch(event)).matched == "menu"


# ---------- 写库仍是原文；总线剥掉命令前缀 ----------


def test_db_keeps_original_but_bus_strips_prefix(env):
    """messages 表仍是平台原文；总线给订阅方的是「剥掉命令前缀后的文本」
    （2026-10-23 契约：前缀一律视为前缀，不管命令匹配开没开）。"""
    received = []

    async def on_message(ev):
        received.append(ev)

    env.bus.subscribe("message.received", on_message)
    raw = f"<@{BOT}> /menu"
    asyncio.run(env.dispatcher.dispatch(EventNormalizer.from_group(_msg(raw))))

    assert [e.content for e in received] == ["menu"]  # @段 + 前缀都剥掉
    assert received[0].at_bot is True

    import sqlite3

    con = sqlite3.connect(str(env.tmp / "probe.db"))
    try:
        rows = con.execute("select content from messages").fetchall()
    finally:
        con.close()
    assert rows == [(raw,)]  # 写库不变，仍是原文


def test_bus_content_unchanged_without_prefix(env):
    """不带命令前缀的消息：总线内容与原文一致（只剥前缀，不多剥）。"""
    received = []

    async def on_message(ev):
        received.append(ev)

    env.bus.subscribe("message.received", on_message)
    raw = f"<@{BOT}> 今天吃什么"
    asyncio.run(env.dispatcher.dispatch(EventNormalizer.from_group(_msg(raw))))
    assert [e.content for e in received] == [raw]
    assert received[0].at_bot is True


def test_bus_strips_prefix_even_when_command_matching_skipped(env_no_prefix):
    """「不管开不开前缀」：command_prefix 为空时 / 是兜底前缀，总线仍剥；
    前缀存在但命令匹配被 no_prefix 拦下时仍要剥（这是本契约的重点）。"""
    received = []

    async def on_message(ev):
        received.append(ev)

    env_no_prefix.bus.subscribe("message.received", on_message)
    # env_no_prefix 的 command_prefix 已被置空 → "/" 作为兜底前缀仍剥掉
    asyncio.run(env_no_prefix.dispatcher.dispatch(EventNormalizer.from_group(_msg("/menu"))))
    assert [e.content for e in received] == ["menu"]
    # 恢复前缀后：即便 no_prefix 配置没变（命令匹配走 prefix 分支），总线仍剥
    env_no_prefix.dispatcher.settings = Settings(
        command_prefix="/",
        no_prefix=NoPrefixConfig(private=True, group_at=True, group_all=False),
    )
    received.clear()
    asyncio.run(env_no_prefix.dispatcher.dispatch(EventNormalizer.from_group(_msg("/menu"))))
    assert [e.content for e in received] == ["menu"]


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
