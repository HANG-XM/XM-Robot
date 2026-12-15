"""群管理服务：入群审批 + 成员禁言 + 禁言查询 + 群成员管理（列表/详情/批量移除/群黑名单）。

官方约束（v2 API，bot.qq.com 文档口径，2026-10 实测核对）：
- 审批：POST /v2/groups/{group_openid}/approval_join_request/{member_openid}，60 QPM，
  机器人需群管理员身份；op=approve 通过 / decline 拒绝（可带拒绝理由与拉黑）。
- 禁言：POST /v2/groups/{group_openid}/restrict_chat_setting，60 QPM，单次 ≤10 人，
  最长 30 天；只能操作普通成员（不能动群主/管理员/机器人）。
- 禁言查询：GET 同 URL，30 QPM，返回全员禁言规则 + 禁言中成员列表。
- 成员列表：GET /v2/groups/{group_openid}/members，游标分页（官方变更记录 20260903）。
- 成员详情：GET /v2/groups/{group_openid}/members/{member_openid}。
- 批量移除：POST /v2/groups/{group_openid}/batch_remove_members，30 QPM，单次 ≤20 人，
  **2026-12 已转正**（不再 11253）：请求体只有 member_openids，响应
  `remove_members_result=success`；需群主与 WEB 管理端各开「移除群成员」开关，
  否则 40103012 / 40103011。
- 群黑名单：GET/POST /v2/groups/{group_openid}/member_blacklist，60 QPM，单次 ≤20 人，
  成员在群中时 add 失败；**内邀白名单，11253**。

设计：与 ActiveMessageService 同范式 —— set_api() 由客户端就绪后注入，
平台异常统一包装为 GroupAdminError（带平台错误码），限频接口用信号量串行化。
成员管理一组接口 botpy-v2 1.0.2 尚无方法，走 Route 旁路调用 botpy 自带 _http。
捕获用 RuntimeError（= 全部 botpy 异常的共同基类）而非 ApiError：
botpy 的 HTTP 层错误类（ForbiddenError / NotFoundError / SequenceNumberError /
ServerError 等）直接继承 RuntimeError，不是 ApiError 子类。
"""

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from botpy.http import Route

from qqbot.framework.errors import GroupAdminError, err_code, translate_api_error
from qqbot.logging import get_logger

log = get_logger("group_admin")

# 成员管理单次上限：批量移除与群黑名单增删都是 20 人/次
MEMBER_BATCH_SIZE = 20

# 群黑名单单页上限（默认 20，最大 100）
BLACKLIST_MAX_LIMIT = 100

# 批量移除的权限开关错误码（官方 2026-12 转正文档；不再报 11253）
REMOVE_GROUP_PERMISSION_DENIED = 40103012  # 群主关闭了群内「移除群成员」开关
REMOVE_BOT_PERMISSION_DENIED = 40103011    # WEB 管理端关闭了机器人「移除群成员」开关


def _chunks(items: list[str], size: int) -> Iterator[list[str]]:
    """把列表切成 ≤size 的片（保持顺序）。"""
    for i in range(0, len(items), size):
        yield items[i : i + size]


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
                    f"入群审批失败(平台 {err_code(e)})：group={group_openid} member={member_openid}"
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
                    f"入群拒绝失败(平台 {err_code(e)})：group={group_openid} member={member_openid}"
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
                    f"禁言查询失败(平台 {err_code(e)})：group={group_openid}"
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
                    f"禁言设置失败(平台 {err_code(e)})：group={group_openid}"
                ) from e

    # ---------- 群成员管理（官方变更记录 20260903，Route 旁路）----------

    def _translate(self, e: BaseException, action: str, detail: str) -> Exception:
        """平台异常 -> GroupAdminError。11253（白名单/内邀）翻译为同族，其余带码包装。"""
        return translate_api_error(e, action, detail, GroupAdminError)

    async def list_members(self, group_openid: str, cursor: str = "") -> dict:
        """群成员列表（游标分页），透传 members + next_cursor（空=末页），不自动翻页。"""
        self._require_api()
        route = Route("GET", "/v2/groups/{group_openid}/members", group_openid=group_openid)
        params = {"cursor": cursor} if cursor else None
        async with self._sem:
            try:
                resp = await self.api._http.request(route, params=params)
            except RuntimeError as e:
                raise self._translate(e, "群成员列表拉取", f"group={group_openid}") from e
        count = len(resp.get("members") or []) if isinstance(resp, dict) else 0
        log.info("群成员列表拉取：{} 条，cursor={}", count, cursor or "（首页）")
        return resp

    async def get_member(self, group_openid: str, member_openid: str) -> dict:
        """群成员详情（用户名、角色、入群时间等），响应原样返回。"""
        self._require_api()
        route = Route(
            "GET",
            "/v2/groups/{group_openid}/members/{member_openid}",
            group_openid=group_openid,
            member_openid=member_openid,
        )
        async with self._sem:
            try:
                return await self.api._http.request(route)
            except RuntimeError as e:
                raise self._translate(
                    e, "群成员详情查询", f"group={group_openid} member={member_openid}"
                ) from e

    async def batch_remove(self, group_openid: str, member_openids: list[str]) -> dict:
        """批量移除群成员（30 QPM，单次 ≤20，超员自动按 20 分片顺序调用）。

        官方 2026-12 转正接口：请求体**只有** `member_openids`，响应
        `{"remove_members_result": "success"}`；权限开关错误码翻成可操作文案。
        成功返回 `{"success": True, "requested": N}`，失败抛 `GroupAdminError`。

        边界：分片顺序执行且整段持锁，中途某片失败时前几片可能已生效——不回滚，
        返回体也不代表「N 个都真被移除了」（成员本来不在群里时平台仍可能回 success）。
        """
        self._require_api()
        if not member_openids:
            raise GroupAdminError("批量移除的成员列表不能为空")
        async with self._sem:
            for chunk in _chunks(member_openids, MEMBER_BATCH_SIZE):
                route = Route(
                    "POST", "/v2/groups/{group_openid}/batch_remove_members",
                    group_openid=group_openid,
                )
                try:
                    resp = await self.api._http.request(
                        route, json={"member_openids": chunk}
                    )
                except RuntimeError as e:
                    code = getattr(e, "code", 0) or 0
                    if code == REMOVE_GROUP_PERMISSION_DENIED:
                        raise GroupAdminError(
                            "批量移除群成员失败：群主已关闭「移除群成员」权限，请在群设置里打开"
                        ) from e
                    if code == REMOVE_BOT_PERMISSION_DENIED:
                        raise GroupAdminError(
                            "批量移除群成员失败：机器人已关闭「移除群成员」权限，请到 WEB 管理端打开"
                        ) from e
                    raise self._translate(
                        e, "批量移除群成员", f"group={group_openid} 本批 {len(chunk)} 人"
                    ) from e
                result = resp.get("remove_members_result") if isinstance(resp, dict) else None
                if result != "success":
                    raise GroupAdminError(
                        f"批量移除群成员失败：平台未返回 success"
                        f"（group={group_openid}，本批 {len(chunk)} 人，响应 {result!r}）"
                    )
        log.info("批量移除成功：请求 %d 个，group=%s", len(member_openids), group_openid)
        return {"success": True, "requested": len(member_openids)}

    async def list_blacklist(self, group_openid: str, cursor: str = "", limit: int = 20) -> dict:
        """群黑名单列表（分页），limit > 100 时截到 100，参数透传不自动翻页。"""
        self._require_api()
        effective_limit = min(limit, BLACKLIST_MAX_LIMIT)
        route = Route("GET", "/v2/groups/{group_openid}/member_blacklist", group_openid=group_openid)
        params: dict = {"limit": effective_limit}
        if cursor:
            params["cursor"] = cursor
        async with self._sem:
            try:
                resp = await self.api._http.request(route, params=params)
            except RuntimeError as e:
                raise self._translate(e, "群黑名单查询", f"group={group_openid}") from e
        count = len(resp.get("members") or []) if isinstance(resp, dict) else 0
        log.info("群黑名单查询：{} 条，cursor={}", count, cursor or "（首页）")
        return resp

    async def blacklist_add(self, group_openid: str, member_openids: list[str]) -> dict:
        """加入群黑名单（60 QPM，单次 ≤20 自动分片；成员在群中时该片 add 失败）。

        返回 `{"fail_openids": [...]}`——各片失败 openid 的合并列表，原样透传不吞。
        """
        return await self._blacklist_op(group_openid, member_openids, "add")

    async def blacklist_remove(self, group_openid: str, member_openids: list[str]) -> dict:
        """移出群黑名单（60 QPM，单次 ≤20 自动分片），返回同 blacklist_add。"""
        return await self._blacklist_op(group_openid, member_openids, "del")

    async def _blacklist_op(
        self, group_openid: str, member_openids: list[str], op: str
    ) -> dict:
        self._require_api()
        if not member_openids:
            raise GroupAdminError(f"群黑名单 {op} 的成员列表不能为空")
        merged_fail: list[str] = []
        async with self._sem:
            for chunk in _chunks(member_openids, MEMBER_BATCH_SIZE):
                route = Route(
                    "POST", "/v2/groups/{group_openid}/member_blacklist",
                    group_openid=group_openid,
                )
                try:
                    resp = await self.api._http.request(
                        route, json={"op": op, "member_openids": chunk}
                    )
                except RuntimeError as e:
                    raise self._translate(
                        e, f"群黑名单 {op}", f"group={group_openid} 本批 {len(chunk)} 人"
                    ) from e
                fails = resp.get("fail_openids") if isinstance(resp, dict) else None
                if fails:
                    merged_fail.extend(fails)
        log.info(
            "群黑名单 %s：请求 %d 个，失败 %d 个，group=%s",
            op, len(member_openids), len(merged_fail), group_openid,
        )
        return {"fail_openids": merged_fail}
