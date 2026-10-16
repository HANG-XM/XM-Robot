"""互动事件（消息按钮点击 / 快捷菜单等）的回应服务。

官方约束（bot.qq.com「互动事件」文档，2026-10 核对，原文引用）：

- 「收到事件后需调用 PUT /interactions/{interaction_id} 接口回应，**否则客户端会
  一直 loading 直到超时**」；
- 「**仅 type=11（消息按钮）和 type=12（快捷菜单）**需要调用 PUT 回应；其他类型
  （消息反馈、清空会话、进出故事集、切换模型、授权等）无需回应」；
- 「同一 interaction_id **只能回应一次**，超时后失效」。

这是「静默失败」的**界面版**：插件不回应，用户看到的是一个永远转圈的按钮。
所以 `Dispatcher.dispatch_event` 在插件 handler 返回后会做一次兜底回应
（handler 成功用 code=0，抛异常用 code=1），并留下 warning 让作者能发现。

`code` 取值（来源：botpy `BotAPI.on_interaction_result` 的 docstring；官方 autogen
页未列出这张表，属框架侧口径）：0=成功，1=操作失败，2=操作频繁，3=重复操作，
4=没有权限，5=仅管理员操作。

设计：与 GroupAdminService / MessageRecallService 同范式 —— `set_api()` 由客户端
就绪后注入，平台异常统一包装为 `InteractionError`。**捕获用 `RuntimeError`**：
botpy 的 HTTP 层错误类（ForbiddenError 403 / NotFoundError 404 / SequenceNumberError
429 / ServerError 500、504 等）全部直接继承 `RuntimeError`，**不是 `ApiError` 的子类**。
"""

from typing import Any

from qqbot.framework.errors import InteractionError
from qqbot.logging import get_logger

log = get_logger("interaction")


class InteractionService:
    """互动事件回应服务。api 参数为 botpy BotAPI。"""

    def __init__(self, api: Any = None) -> None:
        self.api = api

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    async def respond(self, interaction_id: str, code: int = 0) -> None:
        """回应一次互动事件（`PUT /interactions/{interaction_id}`）。

        **同一 interaction_id 只能回应一次**；重复回应会被平台拒绝。
        """
        if self.api is None:
            raise InteractionError("BotAPI 尚未注入（QQ 客户端未连接），无法回应互动事件")
        try:
            await self.api.on_interaction_result(interaction_id=interaction_id, code=code)
        except RuntimeError as e:
            raise self._wrap(e, interaction_id) from e
        log.debug("已回应互动事件：interaction_id={} code={}", interaction_id, code)

    @staticmethod
    def _wrap(e: BaseException, interaction_id: str) -> InteractionError:
        """把平台异常转成带原始信息的 InteractionError。

        `code` 只在平台业务码非 0 时才存在（botpy 对 HTTP 层错误动态附加），
        缺失时退化为「平台异常 <类名>」，不吞掉原始信息。
        """
        code = getattr(e, "code", 0) or 0
        try:
            code = int(code)
        except (TypeError, ValueError):
            code = 0
        detail = f"平台错误码 {code}" if code else f"平台异常 {type(e).__name__}: {e}"
        return InteractionError(f"回应互动事件失败：{detail}；interaction_id={interaction_id}")
