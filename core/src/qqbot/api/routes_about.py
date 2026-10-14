"""关于信息路由：框架/核心/Python/botpy 版本与运行时长。"""

import importlib.metadata
import platform
import time

from fastapi import APIRouter, Depends, Request

from qqbot.api import auth

router = APIRouter(dependencies=[Depends(auth.verify_token)])

# 仓库地址，未配置时为 None，前端将禁用"项目主页"按钮
REPO_URL = None


def _pkg_version(dist_name: str) -> str:
    """读取已安装包的版本；未安装时返回 unknown。"""
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


@router.get("/api/about")
async def about(request: Request) -> dict:
    """关于信息：版本、Bot 名称与运行时长。"""
    bot_name: str | None = None
    provider = request.app.state.bot_status_provider
    if provider is not None:
        bot_name = provider().get("bot_name")
    return {
        "framework_version": _pkg_version("qqbot-core"),
        "core_version": _pkg_version("qqbot-core"),
        "python_version": platform.python_version(),
        "botpy_version": _pkg_version("qq-botpy-v2"),
        "sdk_bot_name": bot_name,
        "uptime": time.time() - request.app.state.started_at,
        "repo_url": REPO_URL,
    }
