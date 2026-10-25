"""菜单与指令面板服务：全局自定义菜单 + 指令面板（原语层）。

官方约束（v2 API，bot.qq.com autogen 文档逐页核对，2026-10）：
- 菜单：GET /v2/menu 查询全局自定义菜单；PUT /v2/menu 修改（5 QPM）。
  请求体 {"menu": {"items": [...]}}，MenuItem.type ∈ switch/send_message/link/menu，
  sub_menu_items 最多 5 个且不支持再嵌套；菜单仅 C2C（单聊）场景生效。
- 指令面板：GET/POST /v2/panels、GET/PUT/DELETE /v2/panels/{panel_id}、
  PUT /v2/panels/{panel_id}/target（60 QPM）。一个机器人最多 20 个面板；
  channel/dm 场景仅支持全局配置（target_type=all），target 仅 c2c/group 支持 specific。

设计：与 GroupAdminService 同范式 —— set_api() 由客户端就绪后注入，
botpy-v2 1.0.2 无此组方法，走 Route 旁路调用 botpy 自带 _http
（鉴权/token 刷新/域名全由它负责），异常包装为 MenuPanelError，
11253 类白名单错误显式翻译。全部薄封装：参数透传、响应原样返回，
**不做**「框架命令注册表 → 菜单项/面板元素」的自动映射（后续设计题）。
"""

from typing import Any

from botpy.http import Route

from qqbot.framework.errors import MenuPanelError, translate_api_error
from qqbot.logging import get_logger

log = get_logger("menu_panel")


class MenuPanelService:
    """自定义菜单 + 指令面板（薄封装）。api 参数为 botpy BotAPI。"""

    def __init__(self, api: Any = None) -> None:
        self.api = api

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    def _require_api(self) -> None:
        if self.api is None:
            raise MenuPanelError("BotAPI 尚未注入（QQ 客户端未连接），无法操作菜单/指令面板")

    # ---------- 自定义菜单（仅 C2C 场景生效）----------

    async def get_menu(self) -> dict:
        """查询全局自定义菜单，响应原样返回。"""
        self._require_api()
        route = Route("GET", "/v2/menu")
        try:
            return await self.api._http.request(route)
        except RuntimeError as e:
            raise translate_api_error(e, "菜单查询", "GET /v2/menu", MenuPanelError) from e

    async def set_menu(self, menu: dict) -> dict:
        """修改全局自定义菜单。

        menu 为官方 Menu 结构：`{"items": [MenuItem, ...]}`，会整体覆盖原有配置，
        返回 `{"version": <新版本号>}`。字段以官方页
        api/v2_menu.put.html 为准（items ≤10，MenuItem.type ∈
        switch/send_message/link/menu），本方法只透传不校验。
        """
        self._require_api()
        route = Route("PUT", "/v2/menu")
        try:
            resp = await self.api._http.request(route, json={"menu": menu})
        except RuntimeError as e:
            raise translate_api_error(e, "菜单修改", "PUT /v2/menu", MenuPanelError) from e
        log.info("自定义菜单已更新：version={}", resp.get("version") if isinstance(resp, dict) else "?")
        return resp

    # ---------- 指令面板 ----------

    async def list_panels(self) -> dict:
        """查询指令面板列表，响应原样返回。"""
        self._require_api()
        route = Route("GET", "/v2/panels")
        try:
            return await self.api._http.request(route)
        except RuntimeError as e:
            raise translate_api_error(e, "指令面板列表查询", "GET /v2/panels", MenuPanelError) from e

    async def create_panel(
        self,
        scope: str,
        panel: dict,
        target_type: str | None = None,
        user_openids: list[str] | None = None,
        group_openids: list[str] | None = None,
    ) -> dict:
        """创建指令面板，返回 `{"panel_id": "..."}`。

        scope ∈ c2c/group/channel/dm；target_type ∈ all/specific（仅 c2c/group
        支持 specific）；panel 为官方 Panel 结构 `{"items": [...], "remark": ...}`。
        可选参数为 None 时不携带该字段。
        """
        self._require_api()
        body: dict = {"scope": scope, "panel": panel}
        if target_type is not None:
            body["target_type"] = target_type
        if user_openids is not None:
            body["user_openids"] = user_openids
        if group_openids is not None:
            body["group_openids"] = group_openids
        route = Route("POST", "/v2/panels")
        try:
            resp = await self.api._http.request(route, json=body)
        except RuntimeError as e:
            raise translate_api_error(e, "指令面板创建", f"scope={scope}", MenuPanelError) from e
        panel_id = resp.get("panel_id") if isinstance(resp, dict) else None
        log.info("指令面板已创建：panel_id={} scope={}", panel_id, scope)
        return resp

    async def get_panel(self, panel_id: str) -> dict:
        """查询指令面板详情，响应原样返回。"""
        self._require_api()
        route = Route("GET", "/v2/panels/{panel_id}", panel_id=panel_id)
        try:
            return await self.api._http.request(route)
        except RuntimeError as e:
            raise translate_api_error(e, "指令面板详情查询", f"panel_id={panel_id}", MenuPanelError) from e

    async def update_panel(self, panel_id: str, panel: dict) -> dict:
        """修改面板元素列表与备注（不影响已关联对象），返回 `{"version": ...}`。

        panel 结构同 create_panel 的 panel 参数，传入后整体覆盖。
        """
        self._require_api()
        route = Route("PUT", "/v2/panels/{panel_id}", panel_id=panel_id)
        try:
            resp = await self.api._http.request(route, json={"panel": panel})
        except RuntimeError as e:
            raise translate_api_error(e, "指令面板修改", f"panel_id={panel_id}", MenuPanelError) from e
        log.info("指令面板已修改：panel_id={}", panel_id)
        return resp

    async def update_panel_target(
        self,
        panel_id: str,
        op: str,
        user_openids: list[str] | None = None,
        group_openids: list[str] | None = None,
    ) -> None:
        """修改面板关联对象：op ∈ add/del；c2c 操作 user_openids，group 操作
        group_openids（单次 ≤20）。channel/dm 全局面板不支持此操作。
        """
        self._require_api()
        body: dict = {"op": op}
        if user_openids is not None:
            body["user_openids"] = user_openids
        if group_openids is not None:
            body["group_openids"] = group_openids
        route = Route("PUT", "/v2/panels/{panel_id}/target", panel_id=panel_id)
        try:
            await self.api._http.request(route, json=body)
        except RuntimeError as e:
            raise translate_api_error(e, "指令面板关联对象修改", f"panel_id={panel_id} op={op}", MenuPanelError) from e
        log.info("指令面板关联对象已更新：panel_id={} op={}", panel_id, op)

    async def delete_panel(self, panel_id: str) -> None:
        """删除指令面板。"""
        self._require_api()
        route = Route("DELETE", "/v2/panels/{panel_id}", panel_id=panel_id)
        try:
            await self.api._http.request(route)
        except RuntimeError as e:
            raise translate_api_error(e, "指令面板删除", f"panel_id={panel_id}", MenuPanelError) from e
        log.info("指令面板已删除：panel_id={}", panel_id)
