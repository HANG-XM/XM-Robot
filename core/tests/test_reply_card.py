"""图文卡片（msg_type=8）：构造校验 + 发送路径 + 落库文本。

botpy 1.0.2 的 `post_group_message` / `post_c2c_message` **没有 card 形参**
（官方 20261028 才加的能力），所以 sender 手拼请求体走 `_http` 旁路。这里用
FakeHttp 钉住 route 与 body，并把 SDK 快路径设成「一调就炸」，证明卡片确实没走它。

另外钉两条容易漏的：
- `_http.request` 超时会**静默返回 None**（botpy 源码 `except asyncio.TimeoutError: return`），
  必须显式判失败，否则库里会多一条没送达的记录；
- 发出去的卡片要在 messages 表里留得下文本，否则消息流出现空气泡。
"""

import asyncio
from types import SimpleNamespace

import pytest
from botpy.errors import ApiError

from qqbot.framework.card import build_card
from qqbot.framework.errors import QQBotFrameworkError, ReplyExhaustedError
from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.sender import MessageSender
from qqbot.storage import db as storage_db

TITLE = "iPhone 17 Pro 正式发布"
DESC = "全新 A20 芯片 / 钛金属机身"
URL = "https://news.qq.com/rain/a/20261014A05XYZ00"
PIC = "https://inews.gtimg.com/newsapp_bt/0/xxx/1000.jpg"


# ---------- 夹具 ----------

class FakeHttp:
    """记录调用的假 botpy HTTP 层。results 依次出队，异常元素会被抛出。"""

    def __init__(self, results=None):
        self.calls: list[tuple[object, dict]] = []
        self._results = list(results if results is not None else [{"id": "M-OK"}])

    async def request(self, route, **kw):
        self.calls.append((route, kw))
        if not self._results:
            return {"id": "M-OK"}
        item = self._results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeApi:
    """SDK 快路径一律炸：卡片只允许走 _http 旁路。"""

    def __init__(self, http):
        self._http = http

    async def post_group_message(self, **kw):
        raise AssertionError("图文卡片不该走 post_group_message（botpy 无 card 形参）")

    async def post_c2c_message(self, **kw):
        raise AssertionError("图文卡片不该走 post_c2c_message（botpy 无 card 形参）")


@pytest.fixture
def probe_db(tmp_path):
    storage_db.init_db(tmp_path / "probe.db")


def _sender(results=None):
    http = FakeHttp(results)
    rm = ReplyManager()
    rm.create_context("MSG1", "GROUP_AT_MESSAGE_CREATE", "group")
    return MessageSender(api=FakeApi(http), reply_manager=rm), http, rm


def _group_event(msg_id="MSG1"):
    return SimpleNamespace(
        msg_id=msg_id, event_id=None, group_openid="G1",
        user_openid="U1", message_scene="group", event_type="GROUP_AT_MESSAGE_CREATE",
    )


def _c2c_event(msg_id="MSG1"):
    return SimpleNamespace(
        msg_id=msg_id, event_id=None, group_openid=None,
        user_openid="U1", message_scene="c2c", event_type="C2C_MESSAGE_CREATE",
    )


# ---------- build_card 校验（官方明写的那几条） ----------

def test_build_card_official_shape():
    assert build_card(TITLE, DESC, URL, PIC) == {
        "type": "tuwen",
        "content": {"title": TITLE, "description": DESC, "url": URL, "pic_url": PIC},
    }


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "x" * 51},
        {"description": "x" * 201},
    ],
)
def test_build_card_rejects_over_length(kwargs):
    base = {"title": TITLE, "description": DESC, "url": URL, "pic_url": PIC}
    base.update(kwargs)
    with pytest.raises(ValueError, match="超长"):
        build_card(**base)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": ""},
        {"description": "   "},
        {"url": ""},
        {"pic_url": None},
    ],
)
def test_build_card_rejects_missing(kwargs):
    base = {"title": TITLE, "description": DESC, "url": URL, "pic_url": PIC}
    base.update(kwargs)
    with pytest.raises(ValueError, match="缺少"):
        build_card(**base)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"url": "http://news.qq.com/a"},
        {"pic_url": "qqbot-media://img_abc"},
        {"pic_url": "ftp://x/y.png"},
    ],
)
def test_build_card_requires_https(kwargs):
    """官方只写了「必须为 https」；qqbot-media:// 能不能用于卡片封面**未验证**，
    本地先按官方口径拦住，避免发一次必然失败的请求。"""
    base = {"title": TITLE, "description": DESC, "url": URL, "pic_url": PIC}
    base.update(kwargs)
    with pytest.raises(ValueError, match="https"):
        build_card(**base)


def test_build_card_boundary_lengths_ok():
    """1-50 / 1-200 是**闭区间**：正好 50 / 200 字符必须通过。"""
    card = build_card("题" * 50, "描" * 200, URL, PIC)
    assert len(card["content"]["title"]) == 50
    assert len(card["content"]["description"]) == 200


# ---------- 发送路径 ----------

def test_reply_card_group_route_and_body(probe_db):
    sender, http, _ = _sender()
    asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, URL, PIC))

    route, kw = http.calls[0]
    assert route.method == "POST"
    assert route.path == "/v2/groups/{group_openid}/messages"
    assert route.parameters == {"group_openid": "G1"}
    body = kw["json"]
    assert body["msg_type"] == 8
    assert body["card"]["type"] == "tuwen"
    assert body["card"]["content"]["pic_url"] == PIC
    assert body["msg_id"] == "MSG1"
    assert body["msg_seq"] == 1
    assert "event_id" not in body


def test_reply_card_c2c_route(probe_db):
    sender, http, rm = _sender()
    rm.create_context("MSG1", "C2C_MESSAGE_CREATE", "c2c")
    asyncio.run(sender.reply_card(_c2c_event(), TITLE, DESC, URL, PIC))

    route, _ = http.calls[0]
    assert route.path == "/v2/users/{user_openid}/messages"
    assert route.parameters == {"user_openid": "U1"}


def test_reply_card_event_id_path_has_no_msg_seq(probe_db):
    """事件型凭据（event_id）不传 msg_seq —— 官方只在 msg_id 路径上定义它。"""
    sender, http, rm = _sender()
    rm.create_context("EV1", "INTERACTION_CREATE", "group")
    event = SimpleNamespace(
        msg_id=None, event_id="EV1", group_openid="G1",
        user_openid="U1", message_scene="group", event_type="INTERACTION_CREATE",
    )
    asyncio.run(sender.reply_card(event, TITLE, DESC, URL, PIC))

    body = http.calls[0][1]["json"]
    assert body["event_id"] == "EV1"
    assert "msg_id" not in body and "msg_seq" not in body


def test_reply_card_maps_40034128_to_reply_exhausted(probe_db):
    err = ApiError("被动回复超限", 40034128)
    sender, _, _ = _sender(results=[err])
    with pytest.raises(ReplyExhaustedError):
        asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, URL, PIC))


def test_reply_card_wraps_other_api_error_with_code(probe_db):
    err = ApiError("消息内容违规", 40034006)
    sender, _, _ = _sender(results=[err])
    with pytest.raises(QQBotFrameworkError, match="40034006"):
        asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, URL, PIC))


def test_reply_card_none_response_is_failure(probe_db):
    """botpy 在超时/连接重置时静默返回 None —— 不能当成功（否则库里多一条假记录）。"""
    sender, _, _ = _sender(results=[None])
    with pytest.raises(QQBotFrameworkError, match="未收到响应"):
        asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, URL, PIC))


def test_reply_card_local_validation_happens_before_send(probe_db):
    """字段不合法时不该发出请求（省一次必然失败的往返）。"""
    sender, http, _ = _sender()
    with pytest.raises(ValueError):
        asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, "http://x", PIC))
    assert http.calls == []


# ---------- 卡片 + 内嵌键盘 ----------

def test_reply_card_with_keyboard_reaches_request_body(probe_db):
    """msg_type=8 走手拼 body，keyboard 必须**显式**塞进去。

    这条钉的是「实现了但没接通」：`_post()` 收了 keyboard，若 `_post_card()` 不往
    body 里写，调用方传来的按钮会被静默丢掉 —— 平台照常收下卡片、只是没有按钮。
    """
    from qqbot.framework.keyboard import build_keyboard

    sender, http, _ = _sender()
    kb = build_keyboard([[{"label": "查看", "data": "/查看"}]])
    asyncio.run(
        sender.reply_card(_group_event(), TITLE, DESC, URL, PIC, keyboard=kb)
    )

    body = http.calls[0][1]["json"]
    assert body["msg_type"] == 8
    assert body["keyboard"] == kb
    button = body["keyboard"]["content"]["rows"][0]["buttons"][0]
    assert button["render_data"]["label"] == "查看"
    assert button["action"]["data"] == "/查看"


def test_reply_card_without_keyboard_omits_field(probe_db):
    """不传就不出现 keyboard 键：塞 `null` 只会多一个平台要校验的字段。"""
    sender, http, _ = _sender()
    asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, URL, PIC))
    assert "keyboard" not in http.calls[0][1]["json"]


# ---------- 落库 ----------

def test_reply_card_records_readable_text(probe_db):
    """msg_type=8 的 content / markdown 都是空的；必须落「[图文卡片] 标题」。

    否则消息流里是一个空气泡（前端只对 msg_type==7 有兜底）。
    """
    from sqlmodel import select

    from qqbot.storage import models as storage_models

    sender, _, _ = _sender()
    asyncio.run(sender.reply_card(_group_event(), TITLE, DESC, URL, PIC))

    with storage_db.get_session() as session:
        rows = session.exec(select(storage_models.Message)).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.direction == "out"
    assert row.message_type == 8
    assert row.content == f"[图文卡片] {TITLE}"
    assert row.msg_id == "MSG1"


def test_reply_records_row_matching_table_columns(probe_db, monkeypatch):
    """写库字段与广播字段刻意不同：message_scene 只在广播里（表里没这一列）。

    断言写库 kwargs 与 models.Message 的列**完全一致**：混进多余字段时，ORM 会
    靠 SQLModel「未知字段静默忽略」兜住 —— 这层隐式兜底不该当成契约，所以钉死
    字段集合，任一侧漂移都要变红。
    """
    from qqbot.storage import models as storage_models

    columns = set(storage_models.Message.model_fields) - {"id", "created_at"}
    captured: dict = {}

    class SpyMessage:
        """只收字段、不入库：抛错会被 _record_sent 的兜底吞掉，不影响发送结果。"""

        def __init__(self, **kw):
            captured.update(kw)
            raise RuntimeError("只收字段")

    class Bus:
        def __init__(self):
            self.events = []

        async def publish(self, topic, payload):
            self.events.append((topic, payload))

    class OkApi:
        """普通被动回复（markdown）走 SDK 快路径，返回成功。"""

        async def post_group_message(self, **kw):
            return {"id": "M-OK"}

        async def post_c2c_message(self, **kw):
            return {"id": "M-OK"}

    monkeypatch.setattr(storage_models, "Message", SpyMessage)

    rm = ReplyManager()
    rm.create_context("MSG1", "GROUP_AT_MESSAGE_CREATE", "group")
    bus = Bus()
    sender = MessageSender(api=OkApi(), reply_manager=rm, bus=bus)

    asyncio.run(sender.reply_markdown(_group_event(), "## hi"))

    assert set(captured) == columns
    assert "message_scene" not in captured
    assert captured["direction"] == "out"
    assert captured["message_type"] == 2
    assert captured["content"] == "## hi"

    topic, payload = bus.events[0]
    assert topic == "message.sent"
    assert payload["message_scene"] == "group"  # 实时过滤只认这个
