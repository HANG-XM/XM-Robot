"""插件上下文：插件唯一能触达框架能力的入口。

插件禁止直接 import botpy；所有能力（回复/主动消息/富媒体/存储/日志）
都经 PluginContext 暴露，并按 plugin.toml 声明的 require 权限做校验。

两种来源：
- 命令触发（`@on_command`）：event 是 `MessageEvent`，有 msg_id → 可被动回复；
- 事件触发（`@on_event`）：event 是 `BotEvent`，**通常没有 msg_id** → 默认不能被动回复，
  只能用 `send_group()` / `send_user()`（需声明 `active_message` 权限）。

**例外**：带 `event_id` 的事件（官方列出的 `INTERACTION_CREATE` /
`GROUP_ADD_ROBOT` / `GROUP_MSG_RECEIVE` / `C2C_MSG_RECEIVE` / `FRIEND_ADD`）
同样可以被动回复 —— `ctx.reply()` 会自动用 `event_id`，**不吃主动消息频控、
也不需要声明 `active_message`**。
"""

from typing import Any

from qqbot.framework.keyboard import build_keyboard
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

    # 互动事件是否已被回应（框架据此判断要不要兜底回应，见 Dispatcher）
    interaction_responded: bool = False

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
        self.interaction_responded = False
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

    # ---------- 被动回复（自动携带被动凭据 + msg_seq） ----------

    def _require_reply_credential(self) -> str:
        """被动回复凭据：消息事件用 `msg_id`，事件型用 `event_id`（官方「二选一」）。

        两者都没有时直接给出**可执行的**错误提示，而不是抛一个看不出下一步的异常。
        """
        credential = getattr(self.event, "msg_id", "") or ""
        if credential:
            return credential
        credential = getattr(self.event, "event_id", None) or ""
        if credential:
            return credential
        raise RuntimeError(
            f"事件 {self.event_type} 既没有 msg_id 也没有 event_id，无法被动回复；"
            "请用 ctx.send_group() / ctx.send_user()（需在 plugin.toml 声明 active_message）"
        )

    async def reply(self, text: str) -> Any:
        self._require_reply_credential()
        return await self.framework.sender.reply(self.event, text)

    async def reply_markdown(
        self,
        md: str,
        keyboard: dict | None = None,
        force_verify: bool = False,
    ) -> Any:
        """Markdown 被动回复（msg_type=2）。keyboard 为内嵌键盘载荷，见 `reply_buttons`。

        force_verify=True：正文图片转存失败时报错并**放弃发送**（默认平台会吞掉、发一条
        图裂消息）。引用 `qqbot-media://` 素材或外部图床、图挂了必须知道时才开。
        """
        self._require_reply_credential()
        return await self.framework.sender.reply_markdown(
            self.event, md, keyboard=keyboard, force_verify=force_verify
        )

    async def reply_buttons(
        self,
        content: str,
        rows: list[list[dict]],
        *,
        use_markdown: bool = True,
    ) -> Any:
        """发一条**带按钮**的消息（内嵌键盘）。rows 见 `qqbot.plugin.build_keyboard()`。

        例：

            await ctx.reply_buttons("请选择：", [
                [{"label": "签到", "data": "/签到"}, {"label": "查询", "data": "/查询"}],
            ])

        use_markdown=True（默认）时按 Markdown 发送（msg_type=2，官方示例口径）。
        **待真机确认**：官方群聊文档只在示例里用 markdown + keyboard，字段说明没有
        写「keyboard 必须配 markdown」；若纯文本 + 按钮在你的机器人上不生效，
        就把 use_markdown 保持 True。
        """
        self._require_reply_credential()
        keyboard = build_keyboard(rows)
        if use_markdown:
            return await self.framework.sender.reply_markdown(self.event, content, keyboard=keyboard)
        return await self.framework.sender.reply(self.event, content, keyboard=keyboard)

    # ---------- 私聊回复群消息发送者（官方 20261117 新增） ----------

    def _private_target_event(self) -> Any:
        """构造「私聊回复发送者」的目标事件（仅群消息可用）。

        群事件里 user_openid 本来就是发送者的 member_openid；投影把发送通道换成
        单聊，凭据（msg_id）与 group_openid 保持原值 —— 见 sender.PrivateReplyEvent。
        """
        from qqbot.framework.sender import PrivateReplyEvent, event_scene

        if event_scene(self.event) != "group":
            raise RuntimeError(
                "reply_private 系列只支持群消息事件；单聊场景请直接用 ctx.reply()"
            )
        return PrivateReplyEvent(self.event)

    async def reply_private(self, text: str) -> Any:
        """私聊回复群消息的发送者（文本）。

        用群消息的 msg_id 作单聊发送的被动凭据 —— 有效期与次数按**群消息规则**计算，
        且与群内回复**共用**次数上限（框架本地按同一凭据计数，天然共用）。
        发送者须与机器人为好友关系，否则平台拒绝（错误原样抛出）。
        """
        self._require_reply_credential()
        return await self.framework.sender.reply_private(self.event, text)

    async def reply_private_markdown(
        self,
        md: str,
        keyboard: dict | None = None,
        force_verify: bool = False,
    ) -> Any:
        """私聊回复群消息的发送者（Markdown，msg_type=2）。凭据与共用规则同 reply_private。"""
        self._require_reply_credential()
        return await self.framework.sender.reply_private_markdown(
            self.event, md, keyboard=keyboard, force_verify=force_verify
        )

    async def reply_private_media(self, file_path: str, file_type: int = 1) -> Any:
        """私聊回复群消息的发送者（富媒体）。

        上传走**单聊端点**（上传端点跨场景不互通），发送以群消息 msg_id 作凭据。
        file_type: 1 图片 2 视频 3 语音 4 文件。
        """
        self._require_reply_credential()
        target = self._private_target_event()
        return await self.framework.rich_media.upload_and_send(
            self, file_path, file_type, event=target
        )

    async def reply_private_card(
        self,
        title: str,
        description: str,
        url: str,
        pic_url: str,
        keyboard: dict | None = None,
    ) -> Any:
        """私聊回复群消息的发送者（图文卡片，msg_type=8）。凭据与共用规则同 reply_private。"""
        self._require_reply_credential()
        return await self.framework.sender.reply_private_card(
            self.event, title, description, url, pic_url, keyboard=keyboard
        )

    async def get_user_info(self, user_openid: str) -> dict:
        """获取用户基本信息（官方 20261116 新增接口，SDK 无此方法、框架自实现）。

        Args:
            user_openid: 用户 OpenID（一般取 event.user_openid / author.member_openid）。

        Returns:
            平台原始字典（昵称、头像等；字段以官方文档为准，框架不裁剪）。
        """
        service = getattr(self.framework, "user_info", None)
        if service is None:
            raise RuntimeError("UserInfoService 未注入，无法查询用户信息")
        return await service.get_user_info(user_openid)

    async def reply_media(self, file_path: str, file_type: int = 1) -> Any:
        """富媒体被动回复：先上传拿 file_info，再以 msg_type=7 发送。

        file_type: 1 图片 2 视频 3 语音 4 文件。
        """
        self._require_reply_credential()
        return await self.framework.rich_media.upload_and_send(self, file_path, file_type)

    async def reply_card(
        self,
        title: str,
        description: str,
        url: str,
        pic_url: str,
        keyboard: dict | None = None,
    ) -> Any:
        """图文卡片被动回复（msg_type=8，群聊单聊都支持，官方 20261028）。

        卡片固定四字段（标题/描述/链接/封面），可再附一组按钮（`build_keyboard()`）。
        想要图文混排 + 按钮，用 `reply_markdown()`；卡片适合「公告 / 攻略链接 / 活动推送」。

        keyboard: **真机未验证**卡片会不会渲染按钮（官方 schema 允许，文档没写）。
        发出去没按钮就改用 `reply_markdown(md, keyboard=...)`。

        Args:
            title: 1–50 字符。
            description: 1–200 字符。
            url: 点击跳转链接，**必须 https**，≤1024 字符。
            pic_url: 封面图，**必须 https**，≤1024 字符。

        Raises:
            ValueError: 字段缺失/超长/非 https（本地先拦，省一次必然失败的请求）。
        """
        self._require_reply_credential()
        return await self.framework.sender.reply_card(
            self.event, title, description, url, pic_url, keyboard=keyboard
        )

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

    async def remove_members(
        self, member_openids: list[str], group_openid: str | None = None
    ) -> dict:
        """批量移除群成员（需声明 `group_member_remove` 权限）。

        `member_openids` 可一次给多个，框架按 20 自动分片（30 QPM）；
        `group_openid` 缺省取事件所属群，单聊事件需显式传入。
        成功返回 `{"success": True, "requested": N}`，失败抛 `GroupAdminError`。

        这是**破坏性操作**：框架不做二次确认，也不校验目标身份，请在命令入口自行把关。
        """
        self._require("group_member_remove")
        if not member_openids:
            raise ValueError("member_openids 不能为空")
        group_id = group_openid or self.group_openid
        if not group_id:
            raise RuntimeError("缺少 group_openid（事件里也没有，请显式传入）")
        return await self.framework.group_admin.batch_remove(group_id, member_openids)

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

    # ---------- 互动事件回应（需权限声明） ----------

    async def respond_interaction(self, code: int = 0, interaction_id: str | None = None) -> None:
        """回应一次互动事件（`PUT /interactions/{id}`）。需声明 `interaction` 权限。

        **type=11（消息按钮）/ 12（快捷菜单）必须回应**，官方原文：「否则客户端会
        一直 loading 直到超时」，且「同一 interaction_id 只能回应一次」。

        ⇒ **先回应，再做其他事**：官方给的窗口是 3 秒，回应之后你才去查数据库、
          发消息都来得及；反过来先做耗时操作再回应，就可能已经超时。

        code（来源：botpy `on_interaction_result` docstring）：
        0=成功，1=操作失败，2=操作频繁，3=重复操作，4=没有权限，5=仅管理员操作。

        interaction_id 缺省取当前事件的 `event_id`（即事件的 `id`）。
        忘了调用的话框架会兜底回应一次（code=0，插件抛异常时为 1）并记 warning。
        """
        self._require("interaction")
        await self._respond_interaction(code, interaction_id)

    async def _respond_interaction(self, code: int, interaction_id: str | None = None) -> None:
        """无权限门的实现（框架兜底回应也走这里）。"""
        iid = interaction_id or getattr(self.event, "event_id", None) or ""
        if not iid:
            raise RuntimeError(
                f"事件 {self.event_type} 不带 event_id，无法定位要回应的互动事件"
            )
        self.interaction_responded = True
        await self.framework.interaction.respond(iid, code)
