"""框架层异常定义。"""


class QQBotFrameworkError(Exception):
    """框架层异常基类。"""


class ReplyExhaustedError(QQBotFrameworkError):
    """被动回复超限或过期。

    触发场景：
    - 本地 msg_seq 超限（C2C 同 msg_id 最多 4 次 / 群聊最多 5 次）或超过 TTL
    - 平台返回 40034128（被动回复超限）
    """


class ActivePermissionError(QQBotFrameworkError):
    """主动消息无权限（平台 40034102）。"""


class ActiveQuotaExceededError(QQBotFrameworkError):
    """主动消息每日额度用尽。"""


class WakeupIntervalError(QQBotFrameworkError):
    """主动消息单关系维度间隔不足。"""


class GroupAdminError(QQBotFrameworkError):
    """群管理操作失败（入群审批 / 禁言），携带平台错误码的场景。"""


class MenuPanelError(QQBotFrameworkError):
    """自定义菜单 / 指令面板操作失败，携带平台错误码的场景。"""


class InteractionError(QQBotFrameworkError):
    """互动事件（消息按钮点击 / 快捷菜单）回应失败。

    平台侧约束（来源：官方「互动事件」文档）：
    - type=11（消息按钮）/ 12（快捷菜单）必须 3 秒内回应，否则用户端一直 loading；
    - 同一 interaction_id 只能回应一次，超时后失效。
    """


class TimerError(QQBotFrameworkError):
    """定时任务注册/参数错误（同插件内重名、非法间隔 / 时刻等）。"""


class RecallError(QQBotFrameworkError):
    """撤回消息失败（超时限 / 无权限 / 参数无效等平台拒绝）。

    平台错误码对照（来源：官方「撤回群聊消息」「撤回单聊消息」错误码表，2026-10 核对）：
    - 40064004 已超出消息撤回时限（群 / 单聊都有，超过 2 分钟）
    - 40062003 无操作权限（群：机器人不是群管理员，或消息不是普通成员发的）
    - 40061001 请求参数无效 / 40061002 msgid 无效 / 306009 user_openid 无效
    - 50065001 平台撤回失败，可稍后重试
    """


# 11253：接口未对当前机器人开放（平台白名单/内邀）。
# 批量移除成员、群黑名单、自定义菜单、指令面板均受此白名单约束。
WHITELIST_REQUIRED_CODE = 11253
WHITELIST_REQUIRED_MESSAGE = "接口未对当前机器人开放（平台白名单/内邀），错误码 11253"


def err_code(e: BaseException) -> str:
    """取平台错误码的可读表示。

    botpy 只在业务码非 0 时才给异常附加 code 属性；HTTP 层错误
    （ForbiddenError / NotFoundError / ServerError 等）没有 code，
    此时退化为响应类名，避免直接访问 e.code 抛 AttributeError。
    """
    code = getattr(e, "code", 0) or 0
    return str(code) if code else type(e).__name__


def translate_api_error(
    e: BaseException, action: str, detail: str, error_cls: type[Exception]
) -> Exception:
    """平台异常 -> 框架异常。11253（白名单/内邀）翻译为**调用方声明的异常类**
    （插件 `except GroupAdminError` / `except MenuPanelError` 能捕到），其余带码包装。"""
    if (getattr(e, "code", 0) or 0) == WHITELIST_REQUIRED_CODE:
        return error_cls(WHITELIST_REQUIRED_MESSAGE)
    return error_cls(f"{action}失败(平台 {err_code(e)})：{detail}")
