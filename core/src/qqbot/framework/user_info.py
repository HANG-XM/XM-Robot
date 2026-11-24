"""用户基本信息服务：GET /v2/users/{user_openid}/info（官方 20261116 新增）。

设计：与 MenuPanelService 同范式 —— set_api() 由客户端就绪后注入，
请求经 botpy 的 `_http` 发出（鉴权 / token / 域名全复用，不重写 HTTP 层）。

SDK 1.0.2 **没有**这个接口（api.py 全量路由无 `/users/{openid}/info`），
只能绕开 SDK 自实现 —— 与素材管理 / 群成员管理 / 菜单面板同一手法。
"""

from typing import Any

from botpy.errors import ApiError

from qqbot.framework.errors import QQBotFrameworkError, err_code
from qqbot.logging import get_logger

log = get_logger("user_info")


class UserInfoService:
    """获取用户基本信息。"""

    def __init__(self, api: Any = None) -> None:
        self.api = api

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    async def get_user_info(self, user_openid: str) -> dict:
        """获取用户基本信息（昵称、头像等）。

        Args:
            user_openid: 用户 OpenID（消息事件的 user_openid / author.member_openid）。

        Returns:
            平台返回的原始字典（字段以官方文档为准，框架不做裁剪 —— 官方加字段
            时插件自动可用）。

        Raises:
            QQBotFrameworkError: 请求失败（含平台拒绝；与机器人非好友等场景）。
        """
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法查询用户信息")
        if not user_openid:
            raise ValueError("user_openid 不能为空")

        from botpy.http import Route

        route = Route("GET", "/v2/users/{user_openid}/info", user_openid=user_openid)
        try:
            resp = await self.api._http.request(route)
        except ApiError as e:
            raise QQBotFrameworkError(
                f"获取用户信息失败({err_code(e)})：user_openid={user_openid}"
            ) from e
        except RuntimeError as e:
            # HTTP 层错误（ForbiddenError / NotFoundError 等，无业务码）
            raise QQBotFrameworkError(
                f"获取用户信息失败({err_code(e)})：user_openid={user_openid}"
            ) from e
        if resp is None:
            # botpy 的 _http 在超时/连接重置时会静默返回 None（见 sender._post_card）
            raise QQBotFrameworkError(
                f"获取用户信息未收到响应（超时或连接中断）：user_openid={user_openid}"
            )
        log.debug("获取用户信息成功：user_openid={}", user_openid)
        return resp
