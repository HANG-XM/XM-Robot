"""GroupAdminService 群成员管理（列表/详情/批量移除/群黑名单）单元测试。

覆盖：Route 方法/路径/路径参数与 json 体 / 21 人自动分片（20+1）与失败合并 /
11253 白名单显式翻译 / fail_openids 原样透传 / cursor-limit 透传与上限截断 /
空列表拦截。全部用 FakeHttp 记录调用，不触网。异步断言用 asyncio.run（既有范式）。
"""

import asyncio

import pytest
from botpy.errors import ApiError, ForbiddenError

from qqbot.framework.errors import (
    WHITELIST_REQUIRED_MESSAGE,
    GroupAdminError,
    QQBotFrameworkError,
)
from qqbot.framework.group_admin import GroupAdminService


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
    svc, http = make_service(results=[{"remove_members_result": "success"}])
    resp = asyncio.run(svc.batch_remove("G1", ["A", "B"]))
    route, kw = http.calls[0]
    assert route.method == "POST"
    assert route.path == "/v2/groups/{group_openid}/batch_remove_members"
    assert kw["json"] == {"member_openids": ["A", "B"], "add_to_member_blacklist": False}
    assert resp == {"fail_openids": []}


def test_batch_remove_blacklist_flag():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.batch_remove("G1", ["A"], add_to_blacklist=True))
    _, kw = http.calls[0]
    assert kw["json"]["add_to_member_blacklist"] is True


def test_batch_remove_21_members_two_chunks_merged():
    """21 个成员 -> 恰好两次请求（20+1），各片失败列表正确合并。"""
    ids = [f"M{i:02d}" for i in range(21)]
    svc, http = make_service(
        results=[
            {"add_to_member_blacklist_fail_openids": ["M03", "M07"]},
            {"add_to_member_blacklist_fail_openids": ["M20"]},
        ]
    )
    resp = asyncio.run(svc.batch_remove("G1", ids))
    assert len(http.calls) == 2
    first = http.calls[0][1]["json"]["member_openids"]
    second = http.calls[1][1]["json"]["member_openids"]
    assert (len(first), len(second)) == (20, 1)
    assert first == ids[:20]
    assert second == ids[20:]
    assert resp == {"fail_openids": ["M03", "M07", "M20"]}


def test_batch_remove_empty_raises():
    svc, http = make_service()
    with pytest.raises(GroupAdminError, match="不能为空"):
        asyncio.run(svc.batch_remove("G1", []))
    assert http.calls == []


def test_batch_remove_11253_translated():
    """11253 -> 显式翻译的 QQBotFrameworkError，原文码保留在消息里。"""
    svc, _ = make_service(results=[ApiError("not invited", 11253)])
    with pytest.raises(QQBotFrameworkError) as excinfo:
        asyncio.run(svc.batch_remove("G1", ["A"]))
    assert type(excinfo.value) is QQBotFrameworkError  # 不是 GroupAdminError 包装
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
    with pytest.raises(QQBotFrameworkError, match="11253"):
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
