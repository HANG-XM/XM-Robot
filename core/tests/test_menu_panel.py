"""MenuPanelService（自定义菜单 + 指令面板）单元测试。

覆盖：Route 方法/路径/路径参数 / PUT 菜单请求体用官方页示例 JSON 原样做夹具 /
create_panel 可选字段缺省不携带 / target 的 op 与 openid 列表 / 11253 白名单
显式翻译 / 其余平台错误带码包装 / API 未注入门。全部用 FakeHttp 记录调用，
不触网。异步断言用 asyncio.run（既有范式）。
"""

import asyncio

import pytest
from botpy.errors import ApiError

from qqbot.framework.errors import (
    WHITELIST_REQUIRED_MESSAGE,
    MenuPanelError,
    QQBotFrameworkError,
)
from qqbot.framework.menu_panel import MenuPanelService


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


def make_service(results=None) -> tuple[MenuPanelService, FakeHttp]:
    http = FakeHttp(results)
    return MenuPanelService(api=FakeApi(http)), http


# 官方页 v2_menu.put.html 请求示例「创建包含多种类型的菜单」原样照搬
OFFICIAL_MENU = {
    "items": [
        {"type": "send_message", "name": "帮助", "send_message": "/help"},
        {"type": "link", "name": "官网", "link": "https://example.com"},
        {
            "type": "menu",
            "name": "更多",
            "sub_menu_items": [
                {"type": "send_message", "name": "设置", "send_message": "/settings"}
            ],
        },
    ]
}

# 官方页 v2_panels.post.html 请求示例「创建 c2c 全局面板」的 panel 部分
OFFICIAL_PANEL = {
    "items": [
        {"type": "command", "name": "查询天气", "desc": "查询当前天气"},
        {"type": "link", "name": "更多服务", "link": "https://example.com"},
    ],
    "remark": "C2C面板",
}


# ---------- 自定义菜单 ----------

def test_get_menu_route():
    svc, http = make_service(results=[{"menu": OFFICIAL_MENU, "version": 3}])
    resp = asyncio.run(svc.get_menu())
    route, kw = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/menu"
    assert kw == {}
    assert resp["version"] == 3


def test_set_menu_official_example_payload():
    """PUT 菜单请求体 = {"menu": <官方示例原样>}，逐字段照搬。"""
    svc, http = make_service(results=[{"version": 1}])
    resp = asyncio.run(svc.set_menu(OFFICIAL_MENU))
    route, kw = http.calls[0]
    assert route.method == "PUT"
    assert route.path == "/v2/menu"
    assert kw["json"] == {"menu": OFFICIAL_MENU}
    assert resp == {"version": 1}


# ---------- 指令面板 ----------

def test_list_panels_route():
    svc, http = make_service(results=[{"panels": []}])
    resp = asyncio.run(svc.list_panels())
    route, _ = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/panels"
    assert resp == {"panels": []}


def test_create_panel_full_body():
    """scope/target_type/group_openids/panel 全量携带（官方 group specific 示例结构）。"""
    svc, http = make_service(results=[{"panel_id": "P1"}])
    resp = asyncio.run(
        svc.create_panel(
            "group", OFFICIAL_PANEL,
            target_type="specific", group_openids=["G1", "G2"],
        )
    )
    route, kw = http.calls[0]
    assert route.method == "POST"
    assert route.path == "/v2/panels"
    assert kw["json"] == {
        "scope": "group",
        "panel": OFFICIAL_PANEL,
        "target_type": "specific",
        "group_openids": ["G1", "G2"],
    }
    assert resp == {"panel_id": "P1"}


def test_create_panel_optional_fields_omitted():
    """可选参数为 None 时不得携带该字段（官方字段不凭空造）。"""
    svc, http = make_service(results=[{"panel_id": "P1"}])
    asyncio.run(svc.create_panel("c2c", OFFICIAL_PANEL))
    _, kw = http.calls[0]
    assert set(kw["json"].keys()) == {"scope", "panel"}


def test_get_panel_route_param():
    svc, http = make_service(results=[{"panel": OFFICIAL_PANEL}])
    resp = asyncio.run(svc.get_panel("P9"))
    route, _ = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/panels/{panel_id}"
    assert route.parameters == {"panel_id": "P9"}
    assert "/panels/P9" in route.url
    assert resp["panel"] == OFFICIAL_PANEL


def test_update_panel_body():
    svc, http = make_service(results=[{"version": 2}])
    resp = asyncio.run(svc.update_panel("P1", OFFICIAL_PANEL))
    route, kw = http.calls[0]
    assert route.method == "PUT"
    assert route.path == "/v2/panels/{panel_id}"
    assert kw["json"] == {"panel": OFFICIAL_PANEL}
    assert resp == {"version": 2}


def test_update_panel_target_body():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.update_panel_target("P1", "add", group_openids=["G3"]))
    route, kw = http.calls[0]
    assert route.method == "PUT"
    assert route.path == "/v2/panels/{panel_id}/target"
    assert route.parameters == {"panel_id": "P1"}
    assert kw["json"] == {"op": "add", "group_openids": ["G3"]}


def test_update_panel_target_del_users():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.update_panel_target("P1", "del", user_openids=["U1"]))
    _, kw = http.calls[0]
    assert kw["json"] == {"op": "del", "user_openids": ["U1"]}


def test_delete_panel_route():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.delete_panel("P1"))
    route, _ = http.calls[0]
    assert route.method == "DELETE"
    assert route.path == "/v2/panels/{panel_id}"
    assert "/panels/P1" in route.url


# ---------- 异常路径 ----------

def test_11253_translated_exact():
    """11253 -> 显式翻译的 QQBotFrameworkError（不是 MenuPanelError 包装）。"""
    svc, _ = make_service(results=[ApiError("not invited", 11253)])
    with pytest.raises(QQBotFrameworkError) as excinfo:
        asyncio.run(svc.set_menu(OFFICIAL_MENU))
    assert type(excinfo.value) is QQBotFrameworkError
    assert str(excinfo.value) == WHITELIST_REQUIRED_MESSAGE


def test_other_error_wrapped_with_code():
    """官方错误码（如 40030006 面板不存在）带码透传。"""
    svc, _ = make_service(results=[ApiError("面板不存在", 40030006), ApiError("面板不存在", 40030006)])
    with pytest.raises(MenuPanelError, match="40030006"):
        asyncio.run(svc.get_panel("NOPE"))
    with pytest.raises(MenuPanelError, match="40030006"):
        asyncio.run(svc.delete_panel("NOPE"))


def test_http_layer_error_wrapped_too():
    from botpy.errors import ForbiddenError

    svc, _ = make_service(results=[ForbiddenError("403")])
    with pytest.raises(MenuPanelError, match="ForbiddenError"):
        asyncio.run(svc.list_panels())


def test_api_not_injected():
    svc = MenuPanelService(api=None)
    for coro in (
        svc.get_menu(),
        svc.set_menu(OFFICIAL_MENU),
        svc.list_panels(),
        svc.create_panel("c2c", OFFICIAL_PANEL),
        svc.get_panel("P1"),
        svc.update_panel("P1", OFFICIAL_PANEL),
        svc.update_panel_target("P1", "add", group_openids=["G1"]),
        svc.delete_panel("P1"),
    ):
        with pytest.raises(MenuPanelError, match="BotAPI"):
            asyncio.run(coro)


# ---------- 接线：服务必须挂上 QQBotApp 装配链 ----------

def test_menu_panel_wired_into_app():
    """防回归：QQBotApp 构造时接收 menu_panel，客户端就绪注入后 api 不为 None。"""
    from types import SimpleNamespace

    from qqbot.app import QQBotApp

    svc = MenuPanelService(api=None)
    app = QQBotApp(
        settings=SimpleNamespace(),
        bus=SimpleNamespace(),
        reply_manager=SimpleNamespace(),
        dispatcher=SimpleNamespace(),
        sender=SimpleNamespace(),
        menu_panel=svc,
    )
    assert app.menu_panel is svc
    # 模拟 _start_qq_client 里客户端就绪后的同款注入语句
    app.menu_panel.set_api(SimpleNamespace())
    assert app.menu_panel.api is not None
