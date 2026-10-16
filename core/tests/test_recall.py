"""MessageRecallService 与 ctx.recall_message 的单元测试。

覆盖：撤回载荷 / 群单聊分流 / 权限门 / message_id 取值优先级 /
平台错误包装（含 botpy HTTP 层错误）/ api 未注入。
全部用 FakeApi，不触网。异步断言用 asyncio.run（与 test_group_admin.py 同范式）。
"""

import asyncio
from types import SimpleNamespace

import pytest
from botpy.errors import ApiError, ForbiddenError

from qqbot.framework.errors import RecallError
from qqbot.framework.events import BotEvent
from qqbot.framework.normalizer import EventNormalizer
from qqbot.framework.recall import MessageRecallService
from qqbot.plugin.context import PluginContext


class FakeApi:
    """记录调用的假 BotAPI。"""

    def __init__(self, error=None):
        self.calls: list[tuple[str, dict]] = []
        self._error = error

    async def recall_group_message(self, **kw):
        self.calls.append(("recall_group", kw))
        if self._error:
            raise self._error
        return ""

    async def recall_c2c_message(self, **kw):
        self.calls.append(("recall_c2c", kw))
        if self._error:
            raise self._error
        return ""


def make_service(error=None):
    api = FakeApi(error)
    return MessageRecallService(api=api), api


def make_ctx(event, permissions, error=None):
    service, _ = make_service(error)
    framework = SimpleNamespace(recall=service)
    return PluginContext(event, framework, "test_plugin", permissions)


def group_command(msg_id="MSG1"):
    """群聊命令上下文。"""
    return EventNormalizer.from_group_at(
        SimpleNamespace(
            author=SimpleNamespace(member_openid="SPEAKER"),
            group_openid="G1",
            id=msg_id,
            event_id="EVT1",
            content="/recall",
            timestamp=None,
            attachments=None,
            mentions=None,
        )
    )


def c2c_command(msg_id="MSG1"):
    """单聊命令上下文。"""
    return EventNormalizer.from_c2c(
        SimpleNamespace(
            author=SimpleNamespace(user_openid="U1"),
            id=msg_id,
            event_id="EVT1",
            content="/recall",
            timestamp=None,
            attachments=None,
        )
    )


def bot_event(**overrides):
    """事件上下文（无 msg_id）。"""
    fields = dict(
        event_type="group_join_request",
        timestamp=0,
        group_openid="G1",
        user_openid="M1",
        join_request_id="JID1",
    )
    fields.update(overrides)
    return BotEvent(**fields)


# ---------- 服务层：载荷 ----------

def test_recall_group_payload():
    svc, api = make_service()
    asyncio.run(svc.recall_group("G1", "M1"))
    assert api.calls == [("recall_group", {"group_openid": "G1", "message_id": "M1"})]


def test_recall_c2c_payload():
    svc, api = make_service()
    asyncio.run(svc.recall_c2c("U1", "M1"))
    assert api.calls == [("recall_c2c", {"openid": "U1", "message_id": "M1"})]


def test_api_not_injected():
    svc = MessageRecallService(api=None)
    with pytest.raises(RecallError, match="BotAPI"):
        asyncio.run(svc.recall_group("G1", "M1"))
    with pytest.raises(RecallError, match="BotAPI"):
        asyncio.run(svc.recall_c2c("U1", "M1"))


# ---------- 服务层：错误包装 ----------

def test_api_error_wrapped_with_hint():
    """40064004 -> 提示「超过 2 分钟」（官方错误码表口径）。"""
    svc, _ = make_service(error=ApiError("超时", 40064004))
    with pytest.raises(RecallError) as ei:
        asyncio.run(svc.recall_group("G1", "M1"))
    msg = str(ei.value)
    assert "40064004" in msg
    assert "2 分钟" in msg


def test_api_error_unknown_code_passthrough():
    svc, _ = make_service(error=ApiError("x", 999999))
    with pytest.raises(RecallError, match="999999"):
        asyncio.run(svc.recall_group("G1", "M1"))


def test_http_layer_error_also_wrapped():
    """botpy 的 HTTP 层错误不是 ApiError 子类，只捕 ApiError 会漏。"""
    svc, _ = make_service(error=ForbiddenError("无权限"))
    with pytest.raises(RecallError, match="ForbiddenError"):
        asyncio.run(svc.recall_group("G1", "M1"))
    with pytest.raises(RecallError, match="ForbiddenError"):
        asyncio.run(svc.recall_c2c("U1", "M1"))


def test_plain_runtime_error_also_wrapped():
    svc, _ = make_service(error=RuntimeError("boom"))
    with pytest.raises(RecallError, match="RuntimeError"):
        asyncio.run(svc.recall_group("G1", "M1"))


def test_success_returns_none():
    svc, _ = make_service()
    assert asyncio.run(svc.recall_group("G1", "M1")) is None


# ---------- ctx 层：权限门 ----------

def test_ctx_requires_recall():
    ctx = make_ctx(group_command(), permissions=["reply"])
    with pytest.raises(PermissionError, match="recall"):
        asyncio.run(ctx.recall_message())


# ---------- ctx 层：取值与分流 ----------

def test_ctx_default_uses_event_msg_id():
    """群聊命令上下文：缺省撤「触发命令的那条消息」。"""
    ctx = make_ctx(group_command(msg_id="MSG1"), permissions=["recall"])
    asyncio.run(ctx.recall_message())
    assert ctx.framework.recall.api.calls == [
        ("recall_group", {"group_openid": "G1", "message_id": "MSG1"})
    ]


def test_ctx_explicit_message_id_wins():
    """显式传参必须压过 event.msg_id。"""
    ctx = make_ctx(group_command(msg_id="MSG1"), permissions=["recall"])
    asyncio.run(ctx.recall_message("OTHER"))
    assert ctx.framework.recall.api.calls == [
        ("recall_group", {"group_openid": "G1", "message_id": "OTHER"})
    ]


def test_ctx_c2c_routes_to_c2c():
    ctx = make_ctx(c2c_command(msg_id="MSG1"), permissions=["recall"])
    asyncio.run(ctx.recall_message())
    assert ctx.framework.recall.api.calls == [
        ("recall_c2c", {"openid": "U1", "message_id": "MSG1"})
    ]


def test_ctx_event_context_without_msg_id_raises():
    ctx = make_ctx(bot_event(), permissions=["recall"])
    with pytest.raises(RuntimeError, match="msg_id"):
        asyncio.run(ctx.recall_message())


def test_ctx_event_context_with_explicit_id_works():
    """事件上下文没有 msg_id，但显式传参仍应走通。"""
    ctx = make_ctx(bot_event(), permissions=["recall"])
    asyncio.run(ctx.recall_message("MSG9"))
    assert ctx.framework.recall.api.calls == [
        ("recall_group", {"group_openid": "G1", "message_id": "MSG9"})
    ]


def test_ctx_without_any_target_raises():
    ctx = make_ctx(bot_event(group_openid=None, user_openid=None), permissions=["recall"])
    with pytest.raises(RuntimeError, match="group_openid"):
        asyncio.run(ctx.recall_message("MSG9"))
