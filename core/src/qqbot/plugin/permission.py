"""插件命令权限模型。

角色等级：SUPERUSER > ADMIN > USER > GUEST。
superuser 名单来自核心配置 Settings.superusers；
当前无独立 admin 名单来源，admin 及以上仅 superuser 可满足（预留扩展）。
"""

from typing import Any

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
    """检查用户是否满足命令所需角色。"""
    role = actual_role(user_openid, config)
    return _RANKS.get(role, 1) >= _RANKS.get(str(required).lower(), 1)
