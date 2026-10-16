"""消息撤回服务：按场景分流到群聊 / 单聊撤回接口。

官方约束（v2 API，bot.qq.com 文档口径，2026-10 核对）：
- 群聊：DELETE /v2/groups/{group_openid}/messages/{message_id}，10 QPS。
  机器人为群管理员时可撤回自己的消息 + 普通群成员的消息（成员消息 ID 取自
  GROUP_AT_MESSAGE_CREATE / GROUP_MESSAGE_CREATE 事件的 d.id）；为普通成员时
  只能撤自己发的（ID 取自发送接口响应）。
- 单聊：DELETE /v2/users/{user_openid}/messages/{message_id}，10 QPS。
  **只能撤回机器人自己发送给该用户的消息。**
- 两者共同限制：**发送超过 2 分钟的消息不可撤回。**

设计：与 GroupAdminService 同范式 —— set_api() 由客户端就绪后注入，
平台异常统一包装为 RecallError（带平台错误码与可执行提示）。

**异常捕获用 `except RuntimeError` 而不是 `except ApiError`**：botpy 的
HTTP 层错误类（ForbiddenError 403 / NotFoundError 404 / SequenceNumberError 429 /
ServerError 500、504 / MethodNotAllowedError 405 / AuthenticationFailedError 401）
全部直接继承 RuntimeError，**不是 ApiError 的子类**（见 botpy/errors.py）。
只捕 ApiError 会漏掉这些路径，表现为「平台明明拒绝了，插件却收到一个 botpy 原始异常」。
"""

from typing import Any

from qqbot.framework.errors import RecallError
from qqbot.logging import get_logger

log = get_logger("recall")

# 平台错误码 -> 可执行提示（来源：官方「撤回群聊消息」「撤回单聊消息」错误码表）
_ERROR_HINTS: dict[int, str] = {
    40064004: "消息发送已超过 2 分钟，平台不允许撤回",
    40062003: "机器人不是群管理员，或该消息不是普通群成员发的",
    40061001: "请求参数无效（群 / 用户 openid 格式不对）",
    40061002: "message_id 格式无效",
    306009: "user_openid 无效",
    50065001: "平台撤回失败，可稍后重试",
}


class MessageRecallService:
    """消息撤回服务。api 参数为 botpy BotAPI。"""

    def __init__(self, api: Any = None) -> None:
        self.api = api

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    def _require_api(self) -> None:
        if self.api is None:
            raise RecallError("BotAPI 尚未注入（QQ 客户端未连接），无法撤回消息")

    async def recall_group(self, group_openid: str, message_id: str) -> None:
        """撤回群聊消息。"""
        self._require_api()
        try:
            await self.api.recall_group_message(
                group_openid=group_openid, message_id=message_id
            )
        except RuntimeError as e:
            raise self._wrap(e, f"group={group_openid} message={message_id}") from e
        log.info("已撤回群消息：group={} message={}", group_openid, message_id)

    async def recall_c2c(self, openid: str, message_id: str) -> None:
        """撤回单聊消息（只能撤机器人自己发出的）。"""
        self._require_api()
        try:
            await self.api.recall_c2c_message(openid=openid, message_id=message_id)
        except RuntimeError as e:
            raise self._wrap(e, f"user={openid} message={message_id}") from e
        log.info("已撤回单聊消息：user={} message={}", openid, message_id)

    @staticmethod
    def _wrap(e: BaseException, target: str) -> RecallError:
        """把平台异常转成带可执行提示的 RecallError。

        code 属性只在平台业务码非 0 时才存在（botpy 对 HTTP 层错误动态附加），
        缺失时退化为「平台异常 <类名>」，不吞掉原始信息。
        """
        code = getattr(e, "code", 0) or 0
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = 0
        if code:
            hint = _ERROR_HINTS.get(code)
            detail = f"平台错误码 {code}" + (f"（{hint}）" if hint else "")
        else:
            detail = f"平台异常 {type(e).__name__}: {e}"
        return RecallError(f"撤回失败：{detail}；{target}")
