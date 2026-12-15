"""GroupAdminService 群成员管理（列表/详情/批量移除/群黑名单）单元测试。

覆盖：Route 方法/路径/路径参数与 json 体（batch_remove 按官方 2026-12 转正形状，
请求体无 add_to_member_blacklist）/ 21 人自动分片（20+1）/ 40103011/40103012 权限开关文案 /
11253 群黑名单内邀翻译 / fail_openids 原样透传 / cursor-limit 透传与上限截断 /
空列表拦截 / ctx.remove_members 权限校验与缺省群。全部用 FakeHttp，不触网。
"""

import asyncio
from types import SimpleNamespace

import pytest
from botpy.errors import ApiError, ForbiddenError

from qqbot.framework.errors import (
    WHITELIST_REQUIRED_MESSAGE,
    GroupAdminError,
)
from qqbot.framework.group_admin import GroupAdminService
from qqbot.plugin.context import PluginContext


# ---------- 夹具 ----------

class FakeHttp:
    """记录调用的假 botpy HTTP 层。results 依次出队，异常元素会被抛出。"""

    def __init__(self, results=None):
        self.calls: list[tuple[object, dict]] = []
        self._results = list(results or [])

    async def request(self, route, **kw):
        self.calls.append((route, kw))
        if not self._results:
            return {}
        item = self._results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeApi:
    def __init__(self, http):
        self._http = http


def make_service(results=None) -> tuple[GroupAdminService, FakeHttp]:
    http = FakeHttp(results)
    return GroupAdminService(api=FakeApi(http)), http


# ---------- 成员列表 / 详情 ----------

def test_list_members_route_and_cursor():
    svc, http = make_service(results=[{"members": [{"member_openid": "M1"}], "next_cursor": "C2"}])
    resp = asyncio.run(svc.list_members("G1", cursor="C1"))
    route, kw = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/groups/{group_openid}/members"
    assert route.parameters == {"group_openid": "G1"}
    assert kw["params"] == {"cursor": "C1"}
    assert resp["next_cursor"] == "C2"


def test_list_members_first_page_no_cursor_param():
    svc, http = make_service(results=[{"members": [], "next_cursor": ""}])
    asyncio.run(svc.list_members("G1"))
    _, kw = http.calls[0]
    assert kw["params"] is None


def test_get_member_route():
    svc, http = make_service(results=[{"username": "张三", "role": "member"}])
    resp = asyncio.run(svc.get_member("G1", "M9"))
    route, _ = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/groups/{group_openid}/members/{member_openid}"
    assert route.parameters == {"group_openid": "G1", "member_openid": "M9"}
    # 路径参数确实被格式化进 URL
    assert "/members/M9" in route.url
    assert resp["username"] == "张三"


# ---------- 批量移除 ----------

def test_batch_remove_payload():
    """官方 2026-12 转正形状：请求体只有 member_openids，一个多余字段都不能有。"""
    svc, http = make_service(results=[{"remove_members_result": "success"}])
    resp = asyncio.run(svc.batch_remove("G1", ["A", "B"]))
    route, kw = http.calls[0]
    assert route.method == "POST"
    assert route.path == "/v2/groups/{group_openid}/batch_remove_members"
    assert kw["json"] == {"member_openids": ["A", "B"]}
    assert "add_to_member_blacklist" not in kw["json"]
    assert resp == {"success": True, "requested": 2}


@pytest.mark.parametrize(
    "code, hint",
    [(40103012, "群主"), (40103011, "WEB 管理端")],
)
def test_batch_remove_permission_codes_actionable(code, hint):
    """权限开关错误码翻成可操作文案，而不是丢给用户一个裸数字。"""
    svc, _ = make_service(results=[ApiError("no permission", code)])
    with pytest.raises(GroupAdminError) as excinfo:
        asyncio.run(svc.batch_remove("G1", ["A"]))
    assert "移除群成员" in str(excinfo.value)
    assert hint in str(excinfo.value)


def test_batch_remove_non_success_response_rejected():
    """平台回了 200 但结果不是 success —— 不能当成功吞掉。"""
    svc, _ = make_service(results=[{"remove_members_result": "partial"}])
    with pytest.raises(GroupAdminError, match="未返回 success"):
        asyncio.run(svc.batch_remove("G1", ["A"]))


def test_batch_remove_21_members_two_chunks():
    """21 个成员 -> 恰好两次请求（20+1），逐片校验官方 success 响应。"""
    ids = [f"M{i:02d}" for i in range(21)]
    svc, http = make_service(
        results=[
            {"remove_members_result": "success"},
            {"remove_members_result": "success"},
        ]
    )
    resp = asyncio.run(svc.batch_remove("G1", ids))
    assert len(http.calls) == 2
    first = http.calls[0][1]["json"]["member_openids"]
    second = http.calls[1][1]["json"]["member_openids"]
    assert (len(first), len(second)) == (20, 1)
    assert first == ids[:20]
    assert second == ids[20:]
    assert all(kw["json"].keys() == {"member_openids"} for _, kw in http.calls)
    assert resp == {"success": True, "requested": 21}


def test_batch_remove_empty_raises():
    svc, http = make_service()
    with pytest.raises(GroupAdminError, match="不能为空"):
        asyncio.run(svc.batch_remove("G1", []))
    assert http.calls == []


def test_batch_remove_11253_translated():
    """11253 -> GroupAdminError（声明类），白名单文案原样保留。"""
    svc, _ = make_service(results=[ApiError("not invited", 11253)])
    with pytest.raises(GroupAdminError) as excinfo:
        asyncio.run(svc.batch_remove("G1", ["A"]))
    assert type(excinfo.value) is GroupAdminError  # 声明的子类，不是基类
    assert str(excinfo.value) == WHITELIST_REQUIRED_MESSAGE
    assert "11253" in str(excinfo.value)


def test_batch_remove_other_error_wrapped_with_code():
    svc, _ = make_service(results=[ApiError("无权限", 40062003)])
    with pytest.raises(GroupAdminError, match="40062003"):
        asyncio.run(svc.batch_remove("G1", ["A"]))


def test_member_http_layer_error_wrapped_too():
    """botpy HTTP 层错误（无 code 属性）同样包装，退化到类名。"""
    svc, _ = make_service(results=[ForbiddenError("403")])
    with pytest.raises(GroupAdminError, match="ForbiddenError"):
        asyncio.run(svc.list_members("G1"))


# ---------- 群黑名单 ----------

def test_blacklist_add_payload_and_fail_passthrough():
    svc, http = make_service(results=[{"fail_openids": ["A"]}, {"fail_openids": []}])
    resp = asyncio.run(svc.blacklist_add("G1", ["A", "B"]))
    route, kw = http.calls[0]
    assert route.method == "POST"
    assert route.path == "/v2/groups/{group_openid}/member_blacklist"
    assert kw["json"] == {"op": "add", "member_openids": ["A", "B"]}
    assert resp == {"fail_openids": ["A"]}  # 原样透传，不吞


def test_blacklist_remove_op_del():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.blacklist_remove("G1", ["A"]))
    _, kw = http.calls[0]
    assert kw["json"] == {"op": "del", "member_openids": ["A"]}


def test_blacklist_add_chunks_over_20():
    ids = [f"M{i:02d}" for i in range(25)]
    svc, http = make_service(results=[{}, {"fail_openids": ["M24"]}])
    resp = asyncio.run(svc.blacklist_add("G1", ids))
    assert len(http.calls) == 2
    assert len(http.calls[0][1]["json"]["member_openids"]) == 20
    assert http.calls[1][1]["json"]["member_openids"] == ids[20:]
    assert resp == {"fail_openids": ["M24"]}


def test_blacklist_empty_raises():
    svc, http = make_service()
    with pytest.raises(GroupAdminError, match="不能为空"):
        asyncio.run(svc.blacklist_add("G1", []))
    assert http.calls == []


def test_blacklist_11253_translated():
    svc, _ = make_service(results=[ApiError("not invited", 11253)])
    with pytest.raises(GroupAdminError, match="11253"):
        asyncio.run(svc.blacklist_add("G1", ["A"]))


# ---------- 黑名单列表 ----------

def test_list_blacklist_default_limit_and_cursor():
    svc, http = make_service(results=[{"members": [{"member_openid": "B1"}]}])
    asyncio.run(svc.list_blacklist("G1"))
    route, kw = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/groups/{group_openid}/member_blacklist"
    assert kw["params"] == {"limit": 20}  # 默认 20，无 cursor 不传


def test_list_blacklist_limit_capped_at_100():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.list_blacklist("G1", cursor="C1", limit=500))
    _, kw = http.calls[0]
    assert kw["params"] == {"limit": 100, "cursor": "C1"}


# ---------- 权限门 ----------

def test_api_not_injected():
    svc = GroupAdminService(api=None)
    for coro in (
        svc.list_members("G1"),
        svc.get_member("G1", "M1"),
        svc.batch_remove("G1", ["A"]),
        svc.list_blacklist("G1"),
        svc.blacklist_add("G1", ["A"]),
    ):
        with pytest.raises(GroupAdminError, match="BotAPI"):
            asyncio.run(coro)


# ---------- ctx.remove_members 快捷方法 ----------

class FakeEvent:
    def __init__(self, group_openid=None):
        self.group_openid = group_openid
        self.user_openid = "U1"


def make_ctx(permissions, group_openid="G1", results=None):
    svc, http = make_service(results)
    framework = SimpleNamespace(group_admin=svc)
    return PluginContext(FakeEvent(group_openid), framework, "test_plugin", permissions), http


def test_ctx_remove_members_defaults_to_event_group():
    ctx, http = make_ctx(
        ["group_member_remove"], results=[{"remove_members_result": "success"}]
    )
    resp = asyncio.run(ctx.remove_members(["A", "B"]))
    assert resp == {"success": True, "requested": 2}
    route, kw = http.calls[0]
    assert route.parameters == {"group_openid": "G1"}
    assert kw["json"] == {"member_openids": ["A", "B"]}


def test_ctx_remove_members_explicit_group_overrides_event():
    ctx, http = make_ctx(
        ["group_member_remove"], group_openid="G1",
        results=[{"remove_members_result": "success"}],
    )
    asyncio.run(ctx.remove_members(["A"], group_openid="G2"))
    assert http.calls[0][0].parameters == {"group_openid": "G2"}


def test_ctx_remove_members_requires_permission():
    ctx, http = make_ctx([])
    with pytest.raises(PermissionError, match="group_member_remove"):
        asyncio.run(ctx.remove_members(["A"]))
    assert http.calls == []


def test_ctx_remove_members_without_group_raises():
    ctx, http = make_ctx(["group_member_remove"], group_openid=None)
    with pytest.raises(RuntimeError, match="group_openid"):
        asyncio.run(ctx.remove_members(["A"]))
    assert http.calls == []


def test_ctx_remove_members_empty_raises():
    ctx, http = make_ctx(["group_member_remove"])
    with pytest.raises(ValueError, match="不能为空"):
        asyncio.run(ctx.remove_members([]))
    assert http.calls == []
