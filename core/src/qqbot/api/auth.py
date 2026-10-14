"""API 鉴权模块：Bearer Token 生成与校验。"""

import secrets

from fastapi import Header, HTTPException, status

# 当前生效的 token（进程内唯一，由 generate_token / set_token 维护）
_TOKEN: str | None = None


def generate_token() -> str:
    """生成随机 token 并保存为当前生效 token。"""
    global _TOKEN
    _TOKEN = secrets.token_urlsafe(32)
    return _TOKEN


def set_token(token: str) -> None:
    """设置当前生效的 token（由 create_app 调用，保证与应用层一致）。"""
    global _TOKEN
    _TOKEN = token


def check_token(token: str | None) -> bool:
    """校验明文 token（用于 WebSocket query 参数场景），恒定时间比较。"""
    if _TOKEN is None or token is None:
        return False
    return secrets.compare_digest(token, _TOKEN)


def check_bearer_header(authorization: str | None) -> bool:
    """校验 Authorization 请求头（Bearer <token>），供 HTTP 中间件使用。"""
    if not authorization:
        return False
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer":
        return False
    return check_token(token)


async def verify_token(authorization: str | None = Header(default=None)) -> None:
    """FastAPI 全局依赖：校验 Authorization: Bearer <token>，失败返回 401。"""
    if _TOKEN is None or authorization is None or authorization != f"Bearer {_TOKEN}":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="无效的鉴权凭证",
            headers={"WWW-Authenticate": "Bearer"},
        )
