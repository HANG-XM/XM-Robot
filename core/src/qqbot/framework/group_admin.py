"""群管理服务：入群审批 + 成员禁言 + 禁言查询。

官方约束（v2 API，bot.qq.com 文档口径，2026-10 实测核对）：
- 审批：POST /v2/groups/{group_openid}/approval_join_request/{member_openid}，60 QPM，
  机器人需群管理员身份；op=approve 通过 / decline 拒绝（可带拒绝理由与拉黑）。
- 禁言：POST /v2/groups/{group_openid}/restrict_chat_setting，60 QPM，单次 ≤10 人，
  最长 30 天；只能操作普通成员（不能动群主/管理员/机器人）。
- 禁言查询：GET 同 URL，30 QPM，返回全员禁言规则 + 禁言中成员列表。

设计：与 ActiveMessageService 同范式 —— set_api() 由客户端就绪后注入，
平台异常统一包装为 GroupAdminError（带平台错误码），60 QPM 用信号量串行化。
捕获用 RuntimeError（= 全部 botpy 异常的共同基类）而非 ApiError：
botpy 的 HTTP 层错误类（ForbiddenError / NotFoundError / SequenceNumberError /
ServerError 等）直接继承 RuntimeError，不是 ApiError 子类。
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

from qqbot.framework.errors import GroupAdminError
from qqbot.logging import get_logger

log = get_logger("group_admin")


def _err_code(e: BaseException) -> str:
    """取平台错误码的可读表示。

    botpy 只在业务码非 0 时才给异常附加 code 属性；HTTP 层错误
    （ForbiddenError / NotFoundError / ServerError 等）没有 code，
    此时退化为响应类名，避免直接访问 e.code 抛 AttributeError。
    """
    code = getattr(e, "code", 0) or 0
    return str(code) if code else type(e).__name__


class GroupAdminService:
    """群管理服务（入群审批 / 禁言）。api 参数为 botpy BotAPI。"""

    # 官方上限：禁言最长 30 天
    MUTE_MAX_MINUTES = 30 * 24 * 60

    def __init__(self, api: Any = None) -> None:
        self.api = api
        # 审批与禁言都是 60 QPM，共用一把信号量（约 1 秒 1 次）
        self._sem = asyncio.Semaphore(1)

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    def _require_api(self) -> None:
        if self.api is None:
            raise GroupAdminError("BotAPI 尚未注入（QQ 客户端未连接），无法执行群管理操作")

    # ---------- 入群审批 ----------

    async def approve_join(
        self, group_openid: str, member_openid: str, join_request_id: str | None = None
    ) -> None:
        """通过入群申请。"""
        self._require_api()
        async with self._sem:
            try:
                await self.api.approve_group_join_request(
                    group_openid=group_openid,
                    member_openid=member_openid,
                    op="approve",
                    join_request_id=join_request_id,
                )
            except RuntimeError as e:
                raise GroupAdminError(
                    f"入群审批失败(平台 {_err_code(e)})：group={group_openid} member={member_openid}"
                ) from e
        log.info("入群审批通过：group={} member={}", group_openid, member_openid)

    async def decline_join(
        self,
        group_openid: str,
        member_openid: str,
        join_request_id: str | None = None,
        reason: str | None = None,
        blacklist: bool = False,
    ) -> None:
        """拒绝入群申请，可带拒绝理由并可选拉黑。"""
        self._require_api()
        async with self._sem:
            try:
                await self.api.approve_group_join_request(
                    group_openid=group_openid,
                    member_openid=member_openid,
                    op="decline",
                    join_request_id=join_request_id,
                    reject_reason=reason,
                    add_to_member_blacklist=blacklist,
                )
            except RuntimeError as e:
                raise GroupAdminError(
                    f"入群拒绝失败(平台 {_err_code(e)})：group={group_openid} member={member_openid}"
                ) from e
        log.info(
            "入群申请已拒绝：group={} member={} 理由={} 拉黑={}",
            group_openid, member_openid, reason or "（无）", blacklist,
        )

    # ---------- 禁言 ----------

    async def mute_member(
        self, group_openid: str, member_openid: str, minutes: int
    ) -> None:
        """禁言群成员。minutes 为分钟数，官方上限 30 天。"""
        if not isinstance(minutes, int) or minutes <= 0:
            raise ValueError(f"禁言时长必须是正整数（分钟），收到：{minutes!r}")
        if minutes > self.MUTE_MAX_MINUTES:
            raise ValueError(
                f"禁言时长超上限：{minutes} 分钟 > 官方上限 {self.MUTE_MAX_MINUTES} 分钟（30 天）"
            )
        expire = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()
        await self._set_mute(
            group_openid,
            [{"op": "add", "member_openid": member_openid, "mute_expire_at": expire}],
        )
        log.info("已禁言：group={} member={} 分钟={}", group_openid, member_openid, minutes)

    async def unmute_member(self, group_openid: str, member_openid: str) -> None:
        """解除禁言（mute_expire_at 传空串 = 立即解除）。"""
        await self._set_mute(
            group_openid,
            [{"op": "del", "member_openid": member_openid, "mute_expire_at": ""}],
        )
        log.info("已解除禁言：group={} member={}", group_openid, member_openid)

    async def get_mute_setting(self, group_openid: str) -> dict:
        """查询群禁言状态：全员禁言规则 + 禁言中成员列表。"""
        self._require_api()
        async with self._sem:
            try:
                return await self.api.get_group_mute_setting(group_openid=group_openid)
            except RuntimeError as e:
                raise GroupAdminError(
                    f"禁言查询失败(平台 {_err_code(e)})：group={group_openid}"
                ) from e

    async def _set_mute(self, group_openid: str, members: list[dict]) -> None:
        self._require_api()
        if len(members) > 10:
            raise ValueError("单次禁言设置不能超过 10 个成员（官方上限）")
        async with self._sem:
            try:
                await self.api.set_group_mute_setting(
                    group_openid=group_openid, members=members
                )
            except RuntimeError as e:
                raise GroupAdminError(
                    f"禁言设置失败(平台 {_err_code(e)})：group={group_openid}"
                ) from e
