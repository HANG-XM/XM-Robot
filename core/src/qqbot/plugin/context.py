"""插件上下文：插件唯一能触达框架能力的入口。

插件禁止直接 import botpy；所有能力（回复/主动消息/富媒体/存储/日志）
都经 PluginContext 暴露，并按 plugin.toml 声明的 require 权限做校验。

两种来源：
- 命令触发（`@on_command`）：event 是 `MessageEvent`，有 msg_id → 可被动回复；
- 事件触发（`@on_event`）：event 是 `BotEvent`，**没有 msg_id** → 不能被动回复，
  只能用 `send_group()` / `send_user()`（需声明 `active_message` 权限）。
"""

from typing import Any

from qqbot.logging import get_logger
from qqbot.storage import db as storage_db
from qqbot.storage.kv import KVStore


class PluginContext:
    """一次命令或事件触发产生的插件上下文。

    - event：标准化事件（`MessageEvent` 或 `BotEvent`）
    - framework：框架组件门面（sender / active_service / rich_media / settings 等）
    - declared_permissions：plugin.toml 中 require 声明的能力列表
    - config / args / raw_content：由框架注入（`config` 与插件实例同源）
    """

    # 显式声明的实例属性（IDE 补全 + 避免"隐式注入"）：由框架在构造后填充
    config: dict = {}
    args: list[str] = []
    raw_content: str = ""

    def __init__(
        self,
        event: Any,
        framework: Any,
        plugin_name: str,
        declared_permissions: list[str] | None,
    ) -> None:
        self.event = event
        self.framework = framework
        self.plugin_name = plugin_name
        self._declared_permissions = set(declared_permissions or [])
        self.args = []
        self.raw_content = getattr(event, "content", "") or ""
        self.config = {}
        self.kv = KVStore(f"plugin:{plugin_name}", storage_db)
        self.logger = get_logger(f"plugin.{plugin_name}")

    # ---------- 事件字段速取（命令与事件两类上下文都适用） ----------

    @property
    def group_openid(self) -> str | None:
        """事件所属群（单聊 / 好友事件为 None）。"""
        return getattr(self.event, "group_openid", None)

    @property
    def user_openid(self) -> str | None:
        """事件相关的用户（群消息为发言人，好友事件为对方）。"""
        return getattr(self.event, "user_openid", None)

    @property
    def event_type(self) -> str:
        return getattr(self.event, "event_type", "")

    # ---------- 权限 ----------

    def has_permission(self, perm: str) -> bool:
        """插件是否声明了某项能力。"""
        return perm in self._declared_permissions

    def _require(self, perm: str) -> None:
        if not self.has_permission(perm):
            raise PermissionError(
                f"插件 {self.plugin_name} 未声明 {perm} 权限（请在 plugin.toml 的 require 中声明）"
            )

    # ---------- 被动回复（自动携带 msg_id + msg_seq） ----------

    def _require_msg_id(self) -> str:
        """被动回复必须有 msg_id；事件上下文没有 → 直接给出可执行的错误提示。"""
        msg_id = getattr(self.event, "msg_id", "") or ""
        if not msg_id:
            raise RuntimeError(
                f"事件 {self.event_type} 没有 msg_id，无法被动回复；"
                "请用 ctx.send_group() / ctx.send_user()（需在 plugin.toml 声明 active_message）"
            )
        return msg_id

    async def reply(self, text: str) -> Any:
        self._require_msg_id()
        return await self.framework.sender.reply(self.event, text)

    async def reply_markdown(self, md: str) -> Any:
        self._require_msg_id()
        return await self.framework.sender.reply_markdown(self.event, md)

    async def reply_media(self, file_path: str, file_type: int = 1) -> Any:
        """富媒体被动回复：先上传拿 file_info，再以 msg_type=7 发送。

        file_type: 1 图片 2 视频 3 语音 4 文件。
        """
        self._require_msg_id()
        return await self.framework.rich_media.upload_and_send(self, file_path, file_type)

    async def typing(self, input_second: int = 10) -> Any:
        """单聊「输入中」状态（msg_type=6，仅 C2C 支持）。"""
        if getattr(self.event, "message_scene", None) != "c2c":
            self.logger.warning("typing 仅支持单聊场景，已忽略")
            return None
        api = self.framework.sender.api
        if api is None:
            raise RuntimeError("BotAPI 尚未注入，无法发送输入中状态")
        return await api.post_c2c_message(
            openid=self.event.user_openid,
            msg_type=6,
            input_notify={"input_type": 1, "input_second": input_second},
        )

    # ---------- 主动消息（需权限声明） ----------

    async def send_active(self, target_id: str, text: str, is_group: bool = False) -> Any:
        """发送主动消息。需声明 active_message 权限。"""
        self._require("active_message")
        service = self.framework.active_service
        if is_group:
            return await service.send_group(target_id, text)
        return await service.send_c2c(target_id, text)

    async def send_group(self, text: str) -> Any:
        """向事件所属群发主动消息（目标自动取自事件）。需声明 active_message。"""
        self._require("active_message")
        target = self.group_openid
        if not target:
            raise RuntimeError(f"事件 {self.event_type} 不带 group_openid，无法发群消息")
        return await self.framework.active_service.send_group(target, text)

    async def send_user(self, text: str) -> Any:
        """向事件相关用户发主动消息（目标自动取自事件）。需声明 active_message。"""
        self._require("active_message")
        target = self.user_openid
        if not target:
            raise RuntimeError(f"事件 {self.event_type} 不带 user_openid，无法发单聊消息")
        return await self.framework.active_service.send_c2c(target, text)

    async def wakeup(self, user_openid: str, text: str) -> Any:
        """互动召回消息。需声明 wakeup 权限。"""
        self._require("wakeup")
        return await self.framework.active_service.wakeup(user_openid, text)

    # ---------- 群管理（需权限声明） ----------

    def _join_fields(self) -> tuple[str, str]:
        """审批所需的 (group_openid, member_openid)，事件字段缺失时给出可执行提示。"""
        group_id = self.group_openid
        member = self.user_openid
        if not group_id or not member:
            raise RuntimeError(
                f"事件 {self.event_type} 不带 group_openid / user_openid，"
                "无法定位审批对象；请显式传 member_openid"
            )
        return group_id, member

    def _request_id_from_event(self) -> str | None:
        return getattr(self.event, "join_request_id", None)

    async def approve_join_request(
        self, member_openid: str | None = None, join_request_id: str | None = None
    ) -> None:
        """通过入群申请。需声明 join_approval 权限。

        在 group_join_request 事件上下文里可不传参数（自动取事件字段）。
        """
        self._require("join_approval")
        group_id, event_member = self._join_fields()
        member = member_openid or event_member
        jid = join_request_id if join_request_id is not None else self._request_id_from_event()
        await self.framework.group_admin.approve_join(group_id, member, jid)

    async def decline_join_request(
        self,
        member_openid: str | None = None,
        reason: str | None = None,
        blacklist: bool = False,
    ) -> None:
        """拒绝入群申请，可带拒绝理由并可选同时拉黑。需声明 join_approval 权限。

        在 group_join_request 事件上下文里可不传 member_openid（自动取事件字段）。
        """
        self._require("join_approval")
        group_id, event_member = self._join_fields()
        member = member_openid or event_member
        jid = self._request_id_from_event()
        await self.framework.group_admin.decline_join(
            group_id, member, jid, reason=reason, blacklist=blacklist
        )

    async def mute_member(self, member_openid: str | None = None, minutes: int = 10) -> None:
        """禁言群成员（minutes 为分钟数，上限 30 天）。需声明 mute 权限。

        member_openid 缺省时：事件上下文取事件相关用户
        （group_join_request 取申请人、群消息取发言人，即「禁言自己」演示场景）。
        """
        self._require("mute")
        group_id = self.group_openid
        if not group_id:
            raise RuntimeError(f"事件 {self.event_type} 不带 group_openid，无法禁言")
        member = member_openid or self.user_openid
        if not member:
            raise RuntimeError("缺少 member_openid（事件里也没有 user_openid）")
        await self.framework.group_admin.mute_member(group_id, member, minutes)

    async def unmute_member(self, member_openid: str | None = None) -> None:
        """解除禁言。需声明 mute 权限。member_openid 缺省时同 mute_member。"""
        self._require("mute")
        group_id = self.group_openid
        if not group_id:
            raise RuntimeError(f"事件 {self.event_type} 不带 group_openid，无法解禁")
        member = member_openid or self.user_openid
        if not member:
            raise RuntimeError("缺少 member_openid（事件里也没有 user_openid）")
        await self.framework.group_admin.unmute_member(group_id, member)

    async def get_mute_setting(self) -> dict:
        """查询当前群禁言状态（全员禁言规则 + 禁言中成员）。需声明 mute 权限。"""
        self._require("mute")
        group_id = self.group_openid
        if not group_id:
            raise RuntimeError(f"事件 {self.event_type} 不带 group_openid，无法查询禁言状态")
        return await self.framework.group_admin.get_mute_setting(group_id)

    # ---------- 撤回消息（需权限声明） ----------

    async def recall_message(self, message_id: str | None = None) -> None:
        """撤回消息。需声明 recall 权限。

        message_id 缺省时取「触发本命令的那条消息」（event.msg_id）。
        按事件形态自动分流：带 group_openid 走群聊撤回，否则走单聊。

        **平台约束**（不是框架的）：
        - 只能撤 2 分钟内的消息；
        - 群聊：机器人为群管理员时可撤自己的 + 普通成员的消息，为普通成员时只能撤自己的；
        - 单聊：**只能撤机器人自己发出的消息** —— 单聊命令上下文里缺省的
          event.msg_id 是「用户发来的消息」，撤它会失败，此时请显式传
          ctx.reply(...) 返回值里的 id。
        """
        self._require("recall")
        mid = message_id or getattr(self.event, "msg_id", "") or ""
        if not mid:
            raise RuntimeError(
                f"事件 {self.event_type} 没有 msg_id，无法撤回触发消息；"
                "请显式传 message_id（例如 ctx.reply() 返回值里的 id）"
            )
        group_id = self.group_openid
        if group_id:
            await self.framework.recall.recall_group(group_id, mid)
            return
        openid = self.user_openid
        if openid:
            await self.framework.recall.recall_c2c(openid, mid)
            return
        raise RuntimeError("事件既不带 group_openid 也不带 user_openid，无法定位撤回目标")
