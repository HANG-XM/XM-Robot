"""互动事件（消息按钮 / 内嵌键盘）与 event_id 被动通道的单元测试。

覆盖：
- `build_keyboard` 的结构与本地校验（**只校验官方文档明写的规则**）
- `BotEventNormalizer.from_interaction` 的字段搬运（type 11~20 全谱，不做过滤）
- `ctx.reply_buttons` 发出的 msg_type / keyboard 载荷
- `ctx.respond_interaction` 的权限门与 PUT 载荷
- **兜底回应**：插件忘了回应时框架补一次（这是「静默失败」的界面版）
- `event_id` 被动通道：带 event_id 的事件能用 `ctx.reply`（消息事件行为不变）

全部用 FakeApi，不触网。异步断言用 asyncio.run（与既有测试同范式）。
"""

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from qqbot.framework.bus import EventBus
from qqbot.framework.dispatcher import Dispatcher
from qqbot.framework.errors import InteractionError
from qqbot.framework.events import (
    EVENT_GROUP_ADD_ROBOT,
    EVENT_GROUP_MSG_RECEIVE,
    EVENT_INTERACTION_CREATE,
    BotEvent,
    BotEventNormalizer,
)
from qqbot.framework.interaction import InteractionService
from qqbot.framework.keyboard import build_keyboard
from qqbot.framework.normalizer import MessageEvent
from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.sender import MessageSender, event_scene, reply_credential
from qqbot.plugin.context import PluginContext
from qqbot.plugin.manager import PluginManager
from qqbot.storage import db as storage_db

# 官方示例的 openid 形状（「互动事件」文档示例 2：群聊 type=11）
GROUP_OPENID = "B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4E5"
MEMBER_OPENID = "A1B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4"
INTERACTION_ID = "06915133-7aef-46ed-94f7-c50939e285ae"


# ---------- 替身与夹具 ----------


class FakeApi:
    """记录调用的假 BotAPI。"""

    def __init__(self, interaction_error: BaseException | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.interaction_error = interaction_error

    async def on_interaction_result(self, **kw):
        self.calls.append(("respond_interaction", kw))
        if self.interaction_error:
            raise self.interaction_error
        return ""

    async def post_group_message(self, **kw):
        self.calls.append(("group_message", kw))
        return {"id": "GM1"}

    async def post_c2c_message(self, **kw):
        self.calls.append(("c2c_message", kw))
        return {"id": "CM1"}


def raw_interaction(**overrides):
    """botpy `Interaction` 的形状（只造框架会读的属性）。"""
    resolved = SimpleNamespace(
        button_id=overrides.pop("button_id", None),
        button_data=overrides.pop("button_data", "confirm:once"),
        message_id=overrides.pop("message_id", None),
        user_id=None,
        feature_id=None,
    )
    base = dict(
        event_id=overrides.pop("event_id", "1b13d569-4610-4ab9-bc51-feecc5def6d4"),
        type=overrides.pop("type", 11),
        scene="c2c",
        user_openid="A1B2C3D4E5F6A1B2C3D4E5F6A1B2C3D4",
        group_openid=None,
        group_member_openid=None,
        timestamp="2026-07-20T21:53:54+08:00",
        raw={"id": "x"},
    )
    base.update(overrides)
    return SimpleNamespace(data=SimpleNamespace(resolved=resolved), **base)


def button_event(**overrides) -> BotEvent:
    """归一化后的群聊按钮点击事件。"""
    base = dict(
        event_type=EVENT_INTERACTION_CREATE,
        event_id=INTERACTION_ID,
        group_openid=GROUP_OPENID,
        user_openid=MEMBER_OPENID,
        scene="group",
        interaction_type=11,
        button_data="cmd:signin",
    )
    base.update(overrides)
    return BotEvent(**base)


def make_ctx(event, permissions: list[str], api: FakeApi | None = None):
    """构造带真实 MessageSender / InteractionService 的上下文（api 是替身）。"""
    api = api or FakeApi()
    rm = ReplyManager()
    rm.create_context(reply_credential(event), event.event_type, event_scene(event))
    framework = SimpleNamespace(
        interaction=InteractionService(api=api),
        sender=MessageSender(api=api, reply_manager=rm),
    )
    return PluginContext(event, framework, "test_plugin", permissions), api


# ---------- build_keyboard ----------


def test_build_keyboard_structure_and_defaults():
    """两层嵌套 + 默认值：type=2、permission 所有人、id 自动生成。"""
    kb = build_keyboard([[{"label": "签到", "data": "/签到"}]])
    assert set(kb) == {"content"}
    buttons = kb["content"]["rows"][0]["buttons"]
    assert len(buttons) == 1
    btn = buttons[0]
    assert btn["render_data"] == {"label": "签到", "style": 0}
    assert btn["action"]["type"] == 2
    assert btn["action"]["data"] == "/签到"
    assert btn["action"]["permission"] == {"type": 2}
    assert btn["id"] == "btn_0_0"


def test_build_keyboard_multi_row_multi_button_ids_unique():
    kb = build_keyboard(
        [
            [{"label": "A", "data": "a"}, {"label": "B", "data": "b"}],
            [{"label": "C", "data": "c"}],
        ]
    )
    rows = kb["content"]["rows"]
    assert len(rows) == 2 and len(rows[0]["buttons"]) == 2 and len(rows[1]["buttons"]) == 1
    ids = [b["id"] for r in rows for b in r["buttons"]]
    assert len(set(ids)) == 3


def test_build_keyboard_keeps_optional_fields():
    """style / visited_label / group_id / 指令按钮专属字段都要透传。"""
    kb = build_keyboard(
        [
            [
                {
                    "label": "确认",
                    "data": "ok",
                    "type": 1,
                    "style": 4,
                    "visited_label": "已确认",
                    "group_id": "g1",
                    "unsupport_tips": "请升级 QQ",
                    "modal": {"content": "确定？"},
                }
            ]
        ]
    )
    btn = kb["content"]["rows"][0]["buttons"][0]
    assert btn["render_data"] == {"label": "确认", "style": 4, "visited_label": "已确认"}
    assert btn["group_id"] == "g1"
    assert btn["action"]["unsupport_tips"] == "请升级 QQ"
    assert btn["action"]["modal"] == {"content": "确定？"}


def test_build_keyboard_jump_button_needs_no_data():
    """type=0（跳转）官方没要求 data。"""
    kb = build_keyboard([[{"label": "官网", "type": 0}]])
    btn = kb["content"]["rows"][0]["buttons"][0]
    assert btn["action"]["type"] == 0
    assert "data" not in btn["action"]


@pytest.mark.parametrize("text", ["十一二三四五六七八九十十", "0123456789x"])
def test_build_keyboard_rejects_label_over_10_chars(text):
    """官方：「按钮文字，最多 10 字符」。"""
    with pytest.raises(ValueError, match="超长"):
        build_keyboard([[{"label": text, "data": "x"}]])


def test_build_keyboard_accepts_exactly_10_chars():
    kb = build_keyboard([[{"label": "0123456789", "data": "x"}]])
    assert kb["content"]["rows"][0]["buttons"][0]["render_data"]["label"] == "0123456789"


@pytest.mark.parametrize("action_type", [1, 2])
def test_build_keyboard_requires_data_for_callback_and_command(action_type):
    """官方：「data ... type=1/2 时必填」。"""
    with pytest.raises(ValueError, match="必须提供 data"):
        build_keyboard([[{"label": "按钮", "type": action_type}]])


def test_build_keyboard_rejects_unknown_action_type():
    with pytest.raises(ValueError, match="只能是 0"):
        build_keyboard([[{"label": "按钮", "data": "x", "type": 9}]])


def test_build_keyboard_rejects_missing_label():
    with pytest.raises(ValueError, match="缺少 label"):
        build_keyboard([[{"data": "x"}]])


def test_build_keyboard_rejects_empty_rows():
    with pytest.raises(ValueError, match="至少需要一行"):
        build_keyboard([])
    with pytest.raises(ValueError, match="没有任何按钮"):
        build_keyboard([[]])


# ---------- BotEventNormalizer.from_interaction ----------


def test_from_interaction_c2c_button():
    ev = BotEventNormalizer.from_interaction(
        raw_interaction(button_id="allow-once", button_data="confirm:once")
    )
    assert ev.event_type == EVENT_INTERACTION_CREATE
    assert ev.interaction_type == 11
    assert ev.button_id == "allow-once"
    assert ev.button_data == "confirm:once"
    assert ev.event_id == "1b13d569-4610-4ab9-bc51-feecc5def6d4"
    assert ev.scene == "c2c"
    assert ev.timestamp > 0


def test_from_interaction_group_button_has_no_button_id():
    """群聊按钮点击通常不带 button_id / message_id（官方示例 2）——不能崩，如实留 None。"""
    ev = BotEventNormalizer.from_interaction(
        raw_interaction(
            scene="group",
            user_openid=None,
            group_openid=GROUP_OPENID,
            group_member_openid=MEMBER_OPENID,
            button_data="eyJjb21tYW5kIjogInNhbXBsZSJ9",
        )
    )
    assert ev.group_openid == GROUP_OPENID
    # 群聊场景操作者在 group_member_openid，框架把它落到 user_openid
    assert ev.user_openid == MEMBER_OPENID
    assert ev.button_id is None
    assert ev.message_id is None
    assert ev.button_data == "eyJjb21tYW5kIjogInNhbXBsZSJ9"


def test_from_interaction_does_not_filter_other_types():
    """订阅 INTERACTION 会收到 type 11~20 全谱 —— 框架不去猜插件想不想要。"""
    for t in (12, 13, 14, 15, 16, 18, 19, 20):
        ev = BotEventNormalizer.from_interaction(raw_interaction(type=t))
        assert ev.interaction_type == t


# ---------- 归一化搬 event_id ----------


def test_manage_events_carry_event_id():
    """GROUP_ADD_ROBOT / GROUP_MSG_RECEIVE 官方支持 event_id 被动回复。"""
    for et in (EVENT_GROUP_ADD_ROBOT, EVENT_GROUP_MSG_RECEIVE):
        raw = SimpleNamespace(
            event_id="EV1", timestamp=1_760_000_000, group_openid="g1",
            op_member_openid="op1", raw={},
        )
        ev = BotEventNormalizer.from_group_manage(raw, et)
        assert ev.event_id == "EV1"


def test_c2c_manage_event_carries_event_id():
    raw = SimpleNamespace(
        event_id="EV2", timestamp=1_760_000_000, openid="u1", scene=None,
        scene_param=None, raw={},
    )
    assert BotEventNormalizer.from_c2c_manage(raw, "friend_add").event_id == "EV2"


def test_group_member_event_tolerates_missing_event_id():
    """群成员事件不在官方 event_id 支持列表里 —— 没有该属性也不能崩。"""
    raw = SimpleNamespace(timestamp=1_760_000_000, group_openid="g1", member_openid="u1", raw={})
    assert BotEventNormalizer.from_group_member(raw, "group_member_add").event_id is None


# ---------- ctx.reply_buttons ----------


def test_ctx_reply_buttons_markdown_payload():
    ctx, api = make_ctx(button_event(), ["reply", "interaction"])
    asyncio.run(ctx.reply_buttons("请选择：", [[{"label": "签到", "data": "/签到"}]]))
    kind, kw = api.calls[0]
    assert kind == "group_message"
    assert kw["msg_type"] == 2
    assert kw["markdown"] == {"content": "请选择："}
    assert kw["keyboard"]["content"]["rows"][0]["buttons"][0]["action"]["data"] == "/签到"
    assert kw["content"] is None


def test_ctx_reply_buttons_plain_text_payload():
    """use_markdown=False → msg_type=0 + content；keyboard 照样带上。"""
    ctx, api = make_ctx(button_event(), ["reply", "interaction"])
    asyncio.run(
        ctx.reply_buttons("请选择：", [[{"label": "签到", "data": "/签到"}]], use_markdown=False)
    )
    _, kw = api.calls[0]
    assert kw["msg_type"] == 0
    assert kw["content"] == "请选择："
    assert kw["markdown"] is None
    assert kw["keyboard"] is not None


def test_ctx_reply_buttons_validates_before_sending():
    """按钮结构不合法时**不发消息**，直接抛可执行的错。"""
    ctx, api = make_ctx(button_event(), ["reply", "interaction"])
    with pytest.raises(ValueError, match="超长"):
        asyncio.run(ctx.reply_buttons("x", [[{"label": "这个按钮文字实在太长了", "data": "d"}]]))
    assert api.calls == []


# ---------- ctx.respond_interaction ----------


def test_respond_interaction_sends_code():
    ctx, api = make_ctx(button_event(), ["interaction"])
    asyncio.run(ctx.respond_interaction(0))
    assert api.calls == [("respond_interaction", {"interaction_id": INTERACTION_ID, "code": 0})]
    assert ctx.interaction_responded is True


def test_respond_interaction_defaults_to_event_id():
    ctx, api = make_ctx(button_event(event_id="EV-9"), ["interaction"])
    asyncio.run(ctx.respond_interaction(4))
    assert api.calls[0][1] == {"interaction_id": "EV-9", "code": 4}


def test_respond_interaction_allows_explicit_id():
    ctx, api = make_ctx(button_event(), ["interaction"])
    asyncio.run(ctx.respond_interaction(1, interaction_id="OTHER"))
    assert api.calls[0][1]["interaction_id"] == "OTHER"


def test_respond_interaction_requires_declared_permission():
    """fail-closed：没声明 interaction 权限就不能回应。"""
    ctx, api = make_ctx(button_event(), ["reply"])
    with pytest.raises(PermissionError, match="interaction"):
        asyncio.run(ctx.respond_interaction(0))
    assert api.calls == []
    assert ctx.interaction_responded is False


def test_respond_interaction_without_event_id_gives_actionable_error():
    ctx, _ = make_ctx(button_event(event_id=None), ["interaction"])
    with pytest.raises(RuntimeError, match="不带 event_id"):
        asyncio.run(ctx.respond_interaction(0))


def test_respond_interaction_wraps_platform_error():
    api = FakeApi(interaction_error=RuntimeError("boom"))
    ctx, _ = make_ctx(button_event(), ["interaction"], api=api)
    with pytest.raises(InteractionError, match="interaction_id"):
        asyncio.run(ctx.respond_interaction(0))


# ---------- event_id 被动通道 ----------


def test_event_id_reply_carries_event_id_and_no_msg_seq():
    """event_id 通道：带 event_id、不带 msg_id，也不带 msg_seq（msg_seq 与 msg_id 联合使用）。"""
    event = button_event()
    ctx, api = make_ctx(event, ["reply"])
    asyncio.run(ctx.reply("收到"))
    kind, kw = api.calls[0]
    assert kind == "group_message"
    assert kw["event_id"] == INTERACTION_ID
    assert kw["msg_id"] is None
    assert kw["msg_seq"] is None


def test_event_id_reply_works_without_active_message():
    """这是 event_id 通道的价值：不吃主动消息频控、也不需要 active_message 权限。"""
    ctx, api = make_ctx(button_event(), ["reply"])
    assert ctx.has_permission("active_message") is False
    asyncio.run(ctx.reply("收到"))
    assert api.calls[0][0] == "group_message"


def test_message_event_reply_never_passes_event_id():
    """`MessageEvent` 走 msg_id + msg_seq，且**不会**把它的 `id`（=event_id）当凭据传出去。

    注意：`MessageEvent` 把事件的 event_id 存在字段 `id` 上，而 `BotEvent` 存在
    `event_id` 上 —— 两者字段名不同，所以「同一个对象既有 msg_id 又有 event_id」
    这个场景**不存在**。历史上这里写过一条 `test_msg_id_still_wins_over_event_id`，
    它承诺的是一个永远走不到的分支（变异测试证明它抓不到任何东西）。现在改成
    验证真实行为：消息事件的请求体里 `event_id` 必须是 None。
    """
    event = MessageEvent(
        id="EV1",
        event_type="GROUP_AT_MESSAGE_CREATE",
        timestamp=0,
        user_openid="u1",
        group_openid="g1",
        msg_id="M1",
        content="hi",
        message_scene="group",
    )
    ctx, api = make_ctx(event, ["reply"])
    asyncio.run(ctx.reply("hi"))
    _, kw = api.calls[0]
    assert kw["msg_id"] == "M1"
    assert kw["event_id"] is None, "消息事件不该把 id 当 event_id 发出去"
    assert kw["msg_seq"] == 1


def test_bot_event_to_payload_includes_new_fields():
    """`BotEvent.to_payload()` 要带上 event_id 与互动字段（WebSocket 推送直接吃它）。"""
    payload = button_event().to_payload()
    for key in ("event_id", "interaction_type", "button_id", "button_data", "message_id"):
        assert key in payload, f"to_payload 少了 {key}"
    assert payload["event_id"] == INTERACTION_ID
    assert payload["interaction_type"] == 11
    assert payload["button_data"] == "cmd:signin"


def test_event_id_reply_c2c_channel():
    """单聊事件（如 FRIEND_ADD）的 event_id 通道也要能走通。"""
    event = BotEvent(
        event_type="friend_add",
        event_id="EV3",
        user_openid="u9",
        scene="c2c",
    )
    ctx, api = make_ctx(event, ["reply"])
    asyncio.run(ctx.reply("你好"))
    kind, kw = api.calls[0]
    assert kind == "c2c_message"
    assert kw["openid"] == "u9"
    assert kw["event_id"] == "EV3"
    assert kw["msg_id"] is None
    assert kw["msg_seq"] is None


def test_reply_without_any_credential_raises_actionable_error():
    event = BotEvent(event_type="group_member_add", group_openid="g1", user_openid="u1")
    ctx, api = make_ctx(event, ["reply"])
    with pytest.raises(RuntimeError, match="send_group"):
        asyncio.run(ctx.reply("hi"))
    assert api.calls == []


# ---------- dispatcher：回复上下文与兜底回应 ----------


_CONST = {
    EVENT_INTERACTION_CREATE: "EVENT_INTERACTION_CREATE",
}


def make_plugin(root: Path, name: str, events: list[str], body: str, require=()) -> Path:
    """生成一个只订阅事件的插件目录（与 test_plugin_events.py 同范式）。"""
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
    """真实 manager + dispatcher + reply_manager，只有 BotAPI 是替身。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    api = FakeApi()
    bus = EventBus()
    # ★ dispatcher 与 sender 必须共用同一个 ReplyManager：
    #   回复上下文由 dispatcher 建立、由 sender 取 seq，分成两个实例就会「查不到上下文」。
    reply_manager = ReplyManager()
    framework = SimpleNamespace(
        bus=bus,
        interaction=InteractionService(api=api),
        sender=MessageSender(api=api, reply_manager=reply_manager),
        active_service=None,
        rich_media=None,
    )
    plugins_dir = tmp_path / "plugins"
    plugins_dir.mkdir()
    manager = PluginManager(str(plugins_dir), framework=framework, watch_plugins=False)
    dispatcher = Dispatcher(bus, reply_manager, plugin_manager=manager, settings=None)
    dispatcher.framework = framework
    yield SimpleNamespace(
        manager=manager, dispatcher=dispatcher, bus=bus, api=api, root=plugins_dir
    )
    storage_db._engine = before


def test_dispatch_event_creates_reply_context_for_event_id(env):
    """带 event_id 的事件会建立被动回复上下文 —— 否则 ctx.reply 会说「没有凭据」。"""
    make_plugin(env.root, "p", [EVENT_INTERACTION_CREATE], 'await ctx.reply("ok")', require=("reply",))
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(button_event()))
    kinds = [c[0] for c in env.api.calls]
    assert "group_message" in kinds, "event_id 没有建立回复上下文 → 发不出去"
    asyncio.run(env.manager.unload_all())


def test_dispatcher_acks_when_plugin_forgets(env):
    """插件没回应 → 框架兜底回应 code=0（否则用户端一直 loading）。"""
    make_plugin(env.root, "p", [EVENT_INTERACTION_CREATE], "pass")
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(button_event()))
    acks = [c[1] for c in env.api.calls if c[0] == "respond_interaction"]
    assert acks == [{"interaction_id": INTERACTION_ID, "code": 0}]
    asyncio.run(env.manager.unload_all())


def test_dispatcher_acks_with_failure_code_when_handler_raises(env):
    """插件抛异常 → 兜底用 code=1（操作失败），别把失败报成成功。"""
    make_plugin(env.root, "p", [EVENT_INTERACTION_CREATE], 'raise RuntimeError("boom")')
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(button_event()))
    acks = [c[1]["code"] for c in env.api.calls if c[0] == "respond_interaction"]
    assert acks == [1]
    asyncio.run(env.manager.unload_all())


def test_dispatcher_does_not_ack_twice(env):
    """插件已经回应过 → 框架不再补（同一 interaction_id 只能回应一次）。"""
    make_plugin(
        env.root, "p", [EVENT_INTERACTION_CREATE],
        "await ctx.respond_interaction(4)", require=("interaction",),
    )
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(button_event()))
    acks = [c[1]["code"] for c in env.api.calls if c[0] == "respond_interaction"]
    assert acks == [4], "插件回应后框架不应再补一次"
    asyncio.run(env.manager.unload_all())


@pytest.mark.parametrize("itype", [13, 14, 15, 16, 18, 19, 20])
def test_dispatcher_skips_ack_for_non_required_types(env, itype):
    """官方：只有 type 11/12 需要回应；其余类型（反馈 / 清空会话 / 切模型 / 授权）框架不补。"""
    make_plugin(env.root, "p", [EVENT_INTERACTION_CREATE], "pass")
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(button_event(interaction_type=itype)))
    assert [c for c in env.api.calls if c[0] == "respond_interaction"] == []
    asyncio.run(env.manager.unload_all())


def test_dispatcher_acks_quick_menu_type_12(env):
    """type=12（单聊快捷菜单）与 11 一样需要回应。"""
    make_plugin(env.root, "p", [EVENT_INTERACTION_CREATE], "pass")
    asyncio.run(env.manager.load_all())
    asyncio.run(env.dispatcher.dispatch_event(button_event(interaction_type=12)))
    acks = [c[1]["code"] for c in env.api.calls if c[0] == "respond_interaction"]
    assert acks == [0]
    asyncio.run(env.manager.unload_all())
