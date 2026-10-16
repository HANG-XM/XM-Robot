"""GroupAdminService 与 ctx 群管理方法的单元测试。

覆盖：审批载荷 / 禁言载荷与校验 / 异常包装 / 权限门 / 事件字段自动取值 /
mentions 规范化。全部用 FakeApi，不触网。异步断言用 asyncio.run（与既有测试同范式）。
"""

import asyncio
from types import SimpleNamespace

import pytest
from botpy.errors import ApiError

from qqbot.framework.errors import GroupAdminError
from qqbot.framework.events import BotEvent
from qqbot.framework.group_admin import GroupAdminService, _err_code
from qqbot.framework.normalizer import EventNormalizer
from qqbot.plugin.context import PluginContext


# ---------- 夹具 ----------

class FakeApi:
    """记录调用的假 BotAPI。"""

    def __init__(self, error: ApiError | None = None):
        self.calls: list[tuple[str, dict]] = []
        self._error = error

    async def approve_group_join_request(self, **kw):
        self.calls.append(("approve_join", kw))
        if self._error:
            raise self._error
        return ""

    async def set_group_mute_setting(self, **kw):
        self.calls.append(("set_mute", kw))
        if self._error:
            raise self._error
        return ""

    async def get_group_mute_setting(self, **kw):
        self.calls.append(("get_mute", kw))
        if self._error:
            raise self._error
        return {"global_rule": {"mode": "none"}, "members": []}


def make_service(error: ApiError | None = None) -> tuple[GroupAdminService, FakeApi]:
    api = FakeApi(error)
    return GroupAdminService(api=api), api


def make_ctx(event, permissions: list[str]) -> PluginContext:
    service, _ = make_service()
    framework = SimpleNamespace(group_admin=service)
    return PluginContext(event, framework, "test_plugin", permissions)


def join_event(**overrides):
    """group_join_request 事件上下文（审批所需字段齐全）。"""
    fields = dict(
        event_type="group_join_request",
        timestamp=0,
        group_openid="G1",
        user_openid="M1",
        join_request_id="JID1",
        username="张三",
    )
    fields.update(overrides)
    return BotEvent(**fields)


def group_message_event(mentions=None, content="hi"):
    """群 @ 消息事件（禁言命令场景）。"""
    return EventNormalizer.from_group_at(
        SimpleNamespace(
            author=SimpleNamespace(member_openid="SPEAKER"),
            group_openid="G1",
            id="MSG1",
            event_id="EVT1",
            content=content,
            timestamp=None,
            attachments=None,
            mentions=mentions,
        )
    )


# ---------- 服务层：审批 ----------

def test_approve_join_payload():
    svc, api = make_service()
    asyncio.run(svc.approve_join("G1", "M1", "JID1"))
    kind, kw = api.calls[0]
    assert kind == "approve_join"
    assert kw["op"] == "approve"
    assert kw["group_openid"] == "G1"
    assert kw["member_openid"] == "M1"
    assert kw["join_request_id"] == "JID1"


def test_decline_join_payload():
    svc, api = make_service()
    asyncio.run(svc.decline_join("G1", "M1", "JID1", reason="广告号", blacklist=True))
    kind, kw = api.calls[0]
    assert kw["op"] == "decline"
    assert kw["reject_reason"] == "广告号"
    assert kw["add_to_member_blacklist"] is True


def test_approve_join_without_request_id():
    """join_request_id 可选（官方文档标记为非必填）。"""
    svc, api = make_service()
    asyncio.run(svc.approve_join("G1", "M1", None))
    _, kw = api.calls[0]
    assert kw["join_request_id"] is None


# ---------- 服务层：禁言 ----------

def test_mute_member_payload_rfc3339():
    svc, api = make_service()
    asyncio.run(svc.mute_member("G1", "M1", 10))
    kind, kw = api.calls[0]
    assert kind == "set_mute"
    members = kw["members"]
    assert len(members) == 1
    item = members[0]
    assert item["op"] == "add"
    assert item["member_openid"] == "M1"
    # RFC3339：含 T 分隔与时区偏移
    assert "T" in item["mute_expire_at"]
    assert "+00:00" in item["mute_expire_at"]


def test_unmute_member_immediate():
    """解除禁言：op=del 且 mute_expire_at 为空串（官方语义：立即解除）。"""
    svc, api = make_service()
    asyncio.run(svc.unmute_member("G1", "M1"))
    _, kw = api.calls[0]
    item = kw["members"][0]
    assert item["op"] == "del"
    assert item["mute_expire_at"] == ""


def test_mute_minutes_validation():
    svc, _ = make_service()
    for bad in (0, -1, "10", 2.5, None):
        with pytest.raises(ValueError):
            asyncio.run(svc.mute_member("G1", "M1", bad))  # type: ignore[arg-type]


def test_mute_over_30_days():
    svc, _ = make_service()
    with pytest.raises(ValueError, match="30 天"):
        asyncio.run(svc.mute_member("G1", "M1", 30 * 24 * 60 + 1))


def test_mute_batch_over_10():
    svc, _ = make_service()
    members = [{"op": "add", "member_openid": f"M{i}", "mute_expire_at": ""} for i in range(11)]
    with pytest.raises(ValueError, match="10"):
        asyncio.run(svc._set_mute("G1", members))


def test_get_mute_setting_passthrough():
    svc, api = make_service()
    result = asyncio.run(svc.get_mute_setting("G1"))
    assert result == {"global_rule": {"mode": "none"}, "members": []}
    assert api.calls[0][0] == "get_mute"


# ---------- 异常路径 ----------

def test_api_not_injected():
    svc = GroupAdminService(api=None)
    with pytest.raises(GroupAdminError, match="BotAPI"):
        asyncio.run(svc.approve_join("G1", "M1"))


def test_api_error_wrapped_with_code():
    svc, _ = make_service(error=ApiError("无权限", 40062003))
    with pytest.raises(GroupAdminError, match="40062003"):
        asyncio.run(svc.approve_join("G1", "M1"))
    with pytest.raises(GroupAdminError, match="40062003"):
        asyncio.run(svc.mute_member("G1", "M1", 10))
    with pytest.raises(GroupAdminError, match="40062003"):
        asyncio.run(svc.get_mute_setting("G1"))


def test_http_layer_error_wrapped_too():
    """botpy 的 HTTP 层错误（403/404/429/5xx）也继承 RuntimeError、不是 ApiError 子类。"""
    from botpy.errors import ForbiddenError

    svc, _ = make_service(error=ForbiddenError("无权限"))
    with pytest.raises(GroupAdminError, match="ForbiddenError"):
        asyncio.run(svc.approve_join("G1", "M1"))
    with pytest.raises(GroupAdminError, match="ForbiddenError"):
        asyncio.run(svc.mute_member("G1", "M1", 10))
    with pytest.raises(GroupAdminError, match="ForbiddenError"):
        asyncio.run(svc.get_mute_setting("G1"))


def test_err_code_falls_back_to_class_name():
    """无 code 属性时退化到响应类名 —— 直接访问 e.code 会抛 AttributeError。"""
    from botpy.errors import ForbiddenError

    assert _err_code(ForbiddenError("x")) == "ForbiddenError"
    assert _err_code(ApiError("x", 40062003)) == "40062003"


# ---------- ctx 层：权限门 ----------

def test_ctx_requires_join_approval():
    ctx = make_ctx(join_event(), permissions=["reply"])
    with pytest.raises(PermissionError, match="join_approval"):
        asyncio.run(ctx.approve_join_request())


def test_ctx_requires_mute():
    ctx = make_ctx(group_message_event(), permissions=["reply"])
    with pytest.raises(PermissionError, match="mute"):
        asyncio.run(ctx.mute_member(minutes=10))


# ---------- ctx 层：事件字段自动取值 ----------

def test_ctx_approve_pulls_event_fields():
    ctx = make_ctx(join_event(), permissions=["join_approval"])
    asyncio.run(ctx.approve_join_request())
    svc = ctx.framework.group_admin
    assert svc.api.calls[0][1]["group_openid"] == "G1"
    assert svc.api.calls[0][1]["member_openid"] == "M1"
    assert svc.api.calls[0][1]["join_request_id"] == "JID1"


def test_ctx_mute_defaults_to_event_user():
    ctx = make_ctx(group_message_event(), permissions=["mute"])
    asyncio.run(ctx.mute_member(minutes=5))
    svc = ctx.framework.group_admin
    item = svc.api.calls[0][1]["members"][0]
    assert item["member_openid"] == "SPEAKER"
    assert item["op"] == "add"


def test_ctx_without_group_raises_runtime():
    event = BotEvent(event_type="friend_add", timestamp=0, user_openid="U1")
    ctx = make_ctx(event, permissions=["mute"])
    with pytest.raises(RuntimeError, match="group_openid"):
        asyncio.run(ctx.mute_member(minutes=5))


# ---------- mentions 规范化 ----------

def test_mentions_normalized():
    event = group_message_event(
        mentions=[
            SimpleNamespace(member_openid="AT1"),
            SimpleNamespace(member_openid="AT2"),
        ]
    )
    assert event.mentions == ["AT1", "AT2"]


def test_mentions_empty_is_none():
    event = group_message_event(mentions=None)
    assert event.mentions is None


def test_mentions_falls_back_to_id():
    """V2User 群外场景可能只有 id 字段。"""
    event = group_message_event(mentions=[SimpleNamespace(id="UID1")])
    assert event.mentions == ["UID1"]


def test_to_payload_contains_mentions():
    event = group_message_event(mentions=[SimpleNamespace(member_openid="AT1")])
    payload = event.to_payload()
    assert payload["mentions"] == ["AT1"]


# ---------- 回归：显式传入的 member_openid 必须生效 ----------

def test_ctx_approve_honours_explicit_member():
    """显式传 member_openid 时，不能静默改用事件里的 user_openid。"""
    ctx = make_ctx(join_event(), permissions=["join_approval"])
    asyncio.run(ctx.approve_join_request(member_openid="OTHER_MEMBER"))
    kw = ctx.framework.group_admin.api.calls[0][1]
    assert kw["member_openid"] == "OTHER_MEMBER"


def test_ctx_decline_honours_explicit_member():
    ctx = make_ctx(join_event(), permissions=["join_approval"])
    asyncio.run(ctx.decline_join_request(member_openid="OTHER_MEMBER", reason="x"))
    kw = ctx.framework.group_admin.api.calls[0][1]
    assert kw["member_openid"] == "OTHER_MEMBER"
