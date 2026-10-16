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
