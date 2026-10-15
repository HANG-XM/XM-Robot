"""插件命令权限模型。

角色等级：SUPERUSER > ADMIN > USER > GUEST。
superuser 名单来自核心配置 Settings.superusers；
当前无独立 admin 名单来源，admin 及以上仅 superuser 可满足（预留扩展）。

安全约定：命令声明的权限级别必须精确匹配上表中的名字（大小写不敏感）。
无法识别的值（拼错、空串、None、把能力名当角色名）一律 **拒绝**，
不允许静默回落到 user 级——否则插件作者的一个错字就会把命令公开给所有人。
"""

from typing import Any

from qqbot.logging import get_logger

log = get_logger("plugin.permission")

SUPERUSER = "superuser"
ADMIN = "admin"
USER = "user"
GUEST = "guest"

_RANKS = {GUEST: 0, USER: 1, ADMIN: 2, SUPERUSER: 3}


def actual_role(user_openid: str, config: Any) -> str:
    """计算用户的实际角色：superuser 名单内为 SUPERUSER，否则为 USER。"""
    superusers = {str(s) for s in getattr(config, "superusers", None) or []}
    return SUPERUSER if str(user_openid) in superusers else USER


def check(user_openid: str, required: str, config: Any) -> bool:
    """检查用户是否满足命令所需角色。

    required 无法识别为合法角色名时返回 False 并告警（fail-closed）。
    """
    role = actual_role(user_openid, config)
    key = str(required).lower()
    if key not in _RANKS:
        log.warning(
            "命令声明的权限级别无法识别，已按拒绝处理：required={!r}（合法值：{}）",
            required,
            "/".join(_RANKS),
        )
        return False
    return _RANKS.get(role, 1) >= _RANKS[key]
