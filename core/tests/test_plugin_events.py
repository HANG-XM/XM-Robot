"""事件钩子：绑定、路由、权限、异常隔离与卸载清理。

用真实 `PluginManager` + 真实 `Dispatcher`（只有框架门面是替身），覆盖
「plugin.toml → loader 扫描 @on_event → manager 绑定 → dispatcher 路由 →
PluginContext 权限门」这条完整链路。
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.events import (
    EVENT_GROUP_ADD_ROBOT,
    EVENT_GROUP_MEMBER_ADD,
    EVENT_GROUP_MEMBER_QUIT,
    BotEvent,
)
from qqbot.framework.client import QQBotClient
from qqbot.plugin.decorators import on_event
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db

# 事件常量在插件里的写法：EVENT_GROUP_MEMBER_ADD -> "EVENT_GROUP_MEMBER_ADD"
_CONST = {
    EVENT_GROUP_MEMBER_ADD: "EVENT_GROUP_MEMBER_ADD",
    EVENT_GROUP_MEMBER_QUIT: "EVENT_GROUP_MEMBER_QUIT",
    EVENT_GROUP_ADD_ROBOT: "EVENT_GROUP_ADD_ROBOT",
}


def make_event_plugin(
    root: Path,
    name: str,
    events: list[str],
    body: str,
    require: tuple[str, ...] = (),
) -> Path:
    """生成一个「只订阅事件」的插件目录；body 是 handler 函数体（可用 self/ctx）。"""
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    req = "[" + ", ".join(f'"{r}"' for r in require) + "]"
    (d / "plugin.toml").write_text(
        f'[plugin]\nname = "{name}"\nversion = "1.0"\n\n[permissions]\nrequire = {req}\n',
        encoding="utf-8",
    )
    consts = ", ".join(_CONST[e] for e in events)
    indented = "\n".join(("        " + line) if line.strip() else "" for line in body.splitlines())
    (d / "main.py").write_text(
        f"from qqbot.plugin import Plugin, on_event, {consts}\n\n\n"
        f"class P(Plugin):\n"
        f"    @on_event({consts})\n"
        f"    async def handle(self, ctx):\n"
        f"{indented}\n",
        encoding="utf-8",
    )
    return d


@pytest.fixture
def env(tmp_path):
    """真实 manager + dispatcher，框架门面用替身（记录主动消息调用）。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    sent: list[tuple] = []

    class FakeActive:
        async def send_group(self, target, text):
            sent.append(("group", target, text))

        async def send_c2c(self, target, text):
            sent.append(("c2c", target, text))

    bus = EventBus()
    framework = SimpleNamespace(
        bus=bus,
        active_service=FakeActive(),
        sender=SimpleNamespace(api=None),
        rich_media=None,
    )
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    manager = PluginManager(str(plugins_dir), framework=framework, watch_plugins=False)
    dispatcher = Dispatcher(bus, None, plugin_manager=manager, settings=None)
    dispatcher.framework = framework
    yield SimpleNamespace(
        manager=manager, dispatcher=dispatcher, bus=bus, sent=sent, root=plugins_dir
    )
    storage_db._engine = before


def _member_event(event_type: str = EVENT_GROUP_MEMBER_ADD, group: str = "g1") -> BotEvent:
    return BotEvent(event_type=event_type, group_openid=group, user_openid="u1")


def test_on_event_rejects_unknown_name():
    """写错事件名在装饰器阶段就报错（不是静默不触发）。"""
    with pytest.raises(ValueError, match="未知事件名"):
        on_event("group_member_joined")
    with pytest.raises(ValueError, match="至少要指定"):
        on_event()


def test_event_routed_to_handler(env):
    make_event_plugin(
        env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD],
        "self.seen = (ctx.event_type, ctx.group_openid, ctx.user_openid)",
    )
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))

    assert env.manager.plugins["welcomer"].seen == (EVENT_GROUP_MEMBER_ADD, "g1", "u1")
    asyncio.run(env.manager.unload_all())


def test_event_published_to_bus(env):
    """事件同时发到总线（供界面/后续推送观察）。"""
    got = []
    env.bus.subscribe("event.received", lambda e: _append(got, e))
    asyncio.run(env.dispatcher.dispatch_event(_member_event(EVENT_GROUP_MEMBER_QUIT)))
    assert [e.event_type for e in got] == [EVENT_GROUP_MEMBER_QUIT]


async def _append(target: list, item) -> None:
    target.append(item)


def test_disabled_plugin_is_skipped(env):
    make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], "self.seen = ctx.event_type")
    asyncio.run(env.manager.load_all())
    asyncio.run(env.manager.disable("welcomer"))  # disable 现为 async：会跑 on_unload 暂停生命周期
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert not hasattr(env.manager.plugins["welcomer"], "seen")
    asyncio.run(env.manager.unload_all())


def test_handler_exception_does_not_block_others(env):
    """一个插件抛异常：不影响同事件的其它订阅者，并发一条 plugin_error 通知。"""
    make_event_plugin(env.root, "bad", [EVENT_GROUP_MEMBER_ADD], "raise RuntimeError('boom')")
    make_event_plugin(env.root, "good", [EVENT_GROUP_MEMBER_ADD], "self.seen = ctx.event_type")
    notes = []

    async def collect(payload):
        notes.append(payload)

    env.bus.subscribe("notify", collect)
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))

    assert env.manager.plugins["good"].seen == EVENT_GROUP_MEMBER_ADD
    assert notes and notes[0]["kind"] == "plugin_error"
    assert "bad@group_member_add" in notes[0]["detail"]
    asyncio.run(env.manager.unload_all())


def test_reply_on_event_fails_with_actionable_message(env):
    """事件既没有 msg_id 也没有 event_id 时：ctx.reply 必须给出可执行的错误提示。

    注意这里用的是 `group_member_add` —— 它**不在**官方 event_id 支持列表里
    （只支持 INTERACTION_CREATE / GROUP_ADD_ROBOT / GROUP_MSG_RECEIVE /
    C2C_MSG_RECEIVE / FRIEND_ADD），所以它仍然回不了。
    """
    make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], 'await ctx.reply("hi")')
    asyncio.run(env.manager.load_all())
    notes = []

    async def collect(payload):
        notes.append(payload)

    env.bus.subscribe("notify", collect)
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))

    assert notes and "msg_id" in notes[0]["detail"] and "event_id" in notes[0]["detail"]
    assert "send_group" in notes[0]["detail"]
    asyncio.run(env.manager.unload_all())


def test_send_group_requires_declared_permission(env):
    """未声明 active_message 时 send_group 必须拒绝（fail-closed）。"""
    make_event_plugin(env.root, "noperm", [EVENT_GROUP_MEMBER_ADD], 'await ctx.send_group("hi")')
    notes = []

    async def collect(payload):
        notes.append(payload)

    env.bus.subscribe("notify", collect)
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert env.sent == []
    assert notes and "active_message" in notes[0]["detail"]
    asyncio.run(env.manager.unload_all())


def test_send_group_uses_event_target(env):
    """声明了权限时，目标自动取自事件（不用插件自己传 openid）。"""
    make_event_plugin(
        env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD],
        'await ctx.send_group("欢迎")', require=("active_message",),
    )
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(_member_event(group="g42")))
    assert env.sent == [("group", "g42", "欢迎")]
    asyncio.run(env.manager.unload_all())


def test_events_unbound_after_unload(env):
    make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], "self.seen = 1")
    asyncio.run(env.manager.load_all())
    assert env.manager.find_event_handlers(EVENT_GROUP_MEMBER_ADD)
    asyncio.run(env.manager.unload_all())
    assert env.manager.find_event_handlers(EVENT_GROUP_MEMBER_ADD) == []


def test_events_rebound_on_reload(env):
    """重载后订阅仍指向**新实例**（旧实例的 handler 必须已摘掉）。"""
    make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], "self.seen = 'v1'")
    asyncio.run(env.manager.load_all())
    old = env.manager.plugins["welcomer"]
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert old.seen == "v1"

    make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], "self.seen = 'v2'")
    result = asyncio.run(env.manager.reload("welcomer"))
    assert result["ok"] is True

    new = env.manager.plugins["welcomer"]
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert new.seen == "v2"
    assert old.seen == "v1"  # 旧实例不再被调用
    asyncio.run(env.manager.unload_all())


def test_plugin_on_load_failure_is_not_kept(env):
    """on_load 抛异常：插件不进列表、命令/事件不残留。"""
    make_event_plugin(
        env.root, "broken", [EVENT_GROUP_MEMBER_ADD],
        "self.seen = 1",
    )
    main = env.root / "broken" / "main.py"
    main.write_text(main.read_text(encoding="utf-8") + "\n\n    async def on_load(self, framework):\n        raise RuntimeError('load boom')\n", encoding="utf-8")

    asyncio.run(env.manager.load_all())
    assert "broken" not in env.manager.plugins
    assert env.manager.find_event_handlers(EVENT_GROUP_MEMBER_ADD) == []


def test_multifile_plugin_command_end_to_end(env):
    """多文件插件的命令也要能走完整链路（相对导入 + 事件同驻一个插件）。"""
    d = env.root / "demos"
    (d / "handlers").mkdir(parents=True)
    (d / "plugin.toml").write_text(
        '[plugin]\nname = "demos"\nversion = "1.0"\n\n[permissions]\nrequire = ["active_message"]\n',
        encoding="utf-8",
    )
    (d / "helper.py").write_text('def tag(x):\n    return f"[{x}]"\n', encoding="utf-8")
    (d / "handlers" / "__init__.py").write_text("", encoding="utf-8")
    (d / "main.py").write_text(
        "from qqbot.plugin import Plugin, on_command, on_event, EVENT_GROUP_MEMBER_ADD\n"
        "from .helper import tag\n"
        "from .handlers import util\n\n\n"
        "class P(Plugin):\n"
        '    @on_command("demos")\n'
        "    async def cmd(self, ctx):\n"
        "        await ctx.reply(tag(util.NAME))\n\n"
        "    @on_event(EVENT_GROUP_MEMBER_ADD)\n"
        "    async def on_member(self, ctx):\n"
        '        await ctx.send_group("welcome")\n',
        encoding="utf-8",
    )
    (d / "handlers" / "util.py").write_text('NAME = "ok"\n', encoding="utf-8")

    asyncio.run(env.manager.load_all())
    plugin = env.manager.plugins["demos"]
    assert plugin.commands == ["demos"]
    assert plugin.events == [EVENT_GROUP_MEMBER_ADD]

    asyncio.run(env.dispatcher.dispatch_event(_member_event(group="g7")))
    assert env.sent == [("group", "g7", "welcome")]
    asyncio.run(env.manager.unload_all())


# ---------- 客户端契约：botpy 按 `on_<事件名>` 动态查找回调 ----------
# botpy 的 client.py::ws_dispatch 用 `hasattr(self, "on_" + event)` 决定是否回调，
# 事件名来自 connection.py 的解析器。名字写错 → 事件**静默丢失**（只落一条 debug 日志），
# 所以这里把「事件名 → 处理方法」逐条钉住。
CLIENT_HANDLERS: dict[str, str] = {
    # 消息（已有）
    "c2c_message_create": "C2C_MESSAGE_CREATE",
    "group_at_message_create": "GROUP_AT_MESSAGE_CREATE",
    "group_message_create": "GROUP_MESSAGE_CREATE",
    # 群 / 好友管理
    "group_add_robot": "group_add_robot",
    "group_del_robot": "group_del_robot",
    "group_msg_receive": "group_msg_receive",
    "group_msg_reject": "group_msg_reject",
    "group_join_request": "group_join_request",
    "friend_add": "friend_add",
    "friend_del": "friend_del",
    "c2c_msg_receive": "c2c_msg_receive",
    "c2c_msg_reject": "c2c_msg_reject",
    # 群成员进出
    "group_member_add": "group_member_add",
    "group_member_quit": "group_member_quit",
    # 互动事件（按钮点击）
    "interaction_create": "interaction_create",
}


def test_client_defines_handler_for_every_event():
    for name in CLIENT_HANDLERS:
        assert hasattr(QQBotClient, f"on_{name}"), f"缺少 on_{name}（该事件会静默丢失）"


class _FakeClient:
    """借用真实的 _dispatch_bot_event（只有 dispatcher 是替身）。"""

    _dispatch_bot_event = QQBotClient._dispatch_bot_event

    def __init__(self, dispatcher):
        self.dispatcher = dispatcher


def test_client_handler_normalizes_and_dispatches():
    """用 botpy 形状的事件对象走一遍 on_group_member_add → dispatcher.dispatch_event。"""
    seen: list = []

    async def record(event):
        seen.append(event)

    fake_self = _FakeClient(SimpleNamespace(dispatch_event=record))
    raw_event = SimpleNamespace(
        timestamp="2026-10-15T10:00:00+08:00",
        group_openid="g1",
        member_openid="u1",
        user_openid=None,
        raw={"group_openid": "g1"},
    )
    asyncio.run(QQBotClient.on_group_member_add(fake_self, raw_event))

    assert len(seen) == 1
    assert seen[0].event_type == EVENT_GROUP_MEMBER_ADD
    assert seen[0].group_openid == "g1"
    assert seen[0].user_openid == "u1"
    assert seen[0].timestamp > 0


def test_client_group_manage_handler_normalizes_op_member():
    """机器人入群/退群：操作者落在 op_member_openid 上。"""
    seen: list = []

    async def record(event):
        seen.append(event)

    fake_self = _FakeClient(SimpleNamespace(dispatch_event=record))
    raw_event = SimpleNamespace(
        timestamp=1_760_000_000, group_openid="g2", op_member_openid="op1", raw={}
    )
    asyncio.run(QQBotClient.on_group_add_robot(fake_self, raw_event))
    assert seen[0].event_type == EVENT_GROUP_ADD_ROBOT
    assert (seen[0].group_openid, seen[0].op_member_openid) == ("g2", "op1")


def test_build_intents_includes_all_subscription_bits():
    """intents=true 必须同时打开三个订阅位 —— **直接验 app 的构造，而不是验 botpy 类**。

    这条测试曾经是「自证的」：它自己 `Intents(public_messages=True,
    group_member_event=True)` 然后断言两个属性为 True —— 无论 `app.py` 怎么写都会绿，
    于是 `app.py` 漏订阅也发现不了。现在改成调 `app.build_intents`，
    改 `app.py` 会真的让这条测试变红。
    """
    from qqbot.app import build_intents

    intents = build_intents(True)
    assert intents.public_messages is True
    assert intents.group_member_event is True
    assert intents.interaction is True, "漏订阅 interaction → 按钮点击事件收不到"

    # 关掉时一个都不订阅（用户在设置里关闭事件能力）
    off = build_intents(False)
    assert not off.public_messages and not off.group_member_event and not off.interaction


def test_on_load_sees_kv_merged_config(env):
    """on_load 里读 self.config 必须是**合并后**的值（KV 覆盖 toml 默认）。

    顺序契约：toml 默认 → 合并 KV → on_load → 进入 plugins 列表。
    插件常在 on_load 里按配置起定时任务，读到旧值会静默按默认值跑。
    """
    from qqbot.storage.kv import KVStore

    make_event_plugin(env.root, "cfgloader", [EVENT_GROUP_MEMBER_ADD], "self.seen = 1")
    main = env.root / "cfgloader" / "main.py"
    main.write_text(
        main.read_text(encoding="utf-8").replace(
            "class P(Plugin):",
            "class P(Plugin):\n    async def on_load(self, framework):\n        self.config_seen = dict(self.config)",
        ),
        encoding="utf-8",
    )
    (env.root / "cfgloader" / "plugin.toml").write_text(
        '[plugin]\nname = "cfgloader"\nversion = "1.0"\n\n[permissions]\nrequire = []\n\n[config]\ngreeting = "toml"\n',
        encoding="utf-8",
    )
    KVStore("plugin_config:cfgloader", storage_db).set("config", {"greeting": "kv"})

    asyncio.run(env.manager.load_all())

    plugin = env.manager.plugins["cfgloader"]
    assert plugin.config_seen == {"greeting": "kv"}
    asyncio.run(env.manager.unload_all())


def test_reload_refreshes_submodule(env):
    """热重载必须让**子模块**的改动生效（走真实 PluginManager.reload）。

    回归：reload 只覆盖顶层模块，子模块仍留在 sys.modules 里，于是新 main.py 的
    `from . import helper` 命中缓存拿到旧对象 —— 表现为「重载只让 main.py 生效，
    插件目录下其它文件永远跑旧代码」，且 reload 仍返回 ok=True（静默失败）。
    """
    d = make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], "self.seen = helper.VALUE")
    main = d / "main.py"
    main.write_text(
        main.read_text(encoding="utf-8").replace(
            "from qqbot.plugin import", "from . import helper\nfrom qqbot.plugin import"
        ),
        encoding="utf-8",
    )
    (d / "helper.py").write_text('VALUE = "v1"\n', encoding="utf-8")

    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert env.manager.plugins["welcomer"].seen == "v1"

    # 只改 helper.py，main.py 一个字不动
    (d / "helper.py").write_text('VALUE = "v2"\n', encoding="utf-8")
    result = asyncio.run(env.manager.reload("welcomer"))
    assert result["ok"] is True

    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert env.manager.plugins["welcomer"].seen == "v2"
    asyncio.run(env.manager.unload_all())


def test_failed_reload_restores_old_submodules(env):
    """重载失败回滚：旧实例的子模块必须回到 sys.modules。

    加载前会清掉旧子模块（否则新 main.py 会拿到旧对象）；加载失败时必须把它们
    放回去，否则 sys.modules 与活着的旧实例不一致 —— 之后函数内的相对导入会
    静默绑到「加载失败的新代码」上。
    """
    d = make_event_plugin(env.root, "welcomer", [EVENT_GROUP_MEMBER_ADD], "self.seen = helper.VALUE")
    main = d / "main.py"
    main.write_text(
        main.read_text(encoding="utf-8").replace(
            "from qqbot.plugin import", "from . import helper\nfrom qqbot.plugin import"
        ),
        encoding="utf-8",
    )
    (d / "helper.py").write_text('VALUE = "v1"\n', encoding="utf-8")
    asyncio.run(env.manager.load_all())

    old_helper = sys.modules["qqbot_plugin_welcomer.helper"]

    main.write_text("def broken(:\n", encoding="utf-8")  # 语法错误：加载阶段即失败
    result = asyncio.run(env.manager.reload("welcomer"))
    assert result["ok"] is False

    assert env.manager.plugins.get("welcomer") is not None
    assert env.manager.find_event_handlers(EVENT_GROUP_MEMBER_ADD)
    assert sys.modules.get("qqbot_plugin_welcomer.helper") is old_helper

    asyncio.run(env.dispatcher.dispatch_event(_member_event()))
    assert env.manager.plugins["welcomer"].seen == "v1"
    asyncio.run(env.manager.unload_all())
