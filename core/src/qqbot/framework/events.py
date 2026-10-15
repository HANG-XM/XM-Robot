"""非消息事件（群管 / 好友 / 消息送达状态）的标准化事件与名称常量。

消息事件走 `normalizer.MessageEvent`；这里承载的是**没有 msg_id** 的那类事件，
插件不能对它们被动回复（详见 `plugin.context.PluginContext`）。

事件名沿用平台命名（小写），插件里用 `qqbot.plugin` 导出的常量引用，
不要写字符串字面量。
"""

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

# ---------- 群 / 好友管理事件（Intents.public_messages） ----------
EVENT_GROUP_ADD_ROBOT = "group_add_robot"
EVENT_GROUP_DEL_ROBOT = "group_del_robot"
EVENT_FRIEND_ADD = "friend_add"
EVENT_FRIEND_DEL = "friend_del"
EVENT_GROUP_JOIN_REQUEST = "group_join_request"

# ---------- 主动消息送达状态（Intents.public_messages） ----------
EVENT_GROUP_MSG_RECEIVE = "group_msg_receive"
EVENT_GROUP_MSG_REJECT = "group_msg_reject"
EVENT_C2C_MSG_RECEIVE = "c2c_msg_receive"
EVENT_C2C_MSG_REJECT = "c2c_msg_reject"

# ---------- 群成员进出（Intents.group_member_event） ----------
EVENT_GROUP_MEMBER_ADD = "group_member_add"
EVENT_GROUP_MEMBER_QUIT = "group_member_quit"

# 全部可订阅事件名（供校验与文档生成）
ALL_EVENTS: tuple[str, ...] = (
    EVENT_GROUP_ADD_ROBOT,
    EVENT_GROUP_DEL_ROBOT,
    EVENT_FRIEND_ADD,
    EVENT_FRIEND_DEL,
    EVENT_GROUP_JOIN_REQUEST,
    EVENT_GROUP_MSG_RECEIVE,
    EVENT_GROUP_MSG_REJECT,
    EVENT_C2C_MSG_RECEIVE,
    EVENT_C2C_MSG_REJECT,
    EVENT_GROUP_MEMBER_ADD,
    EVENT_GROUP_MEMBER_QUIT,
)

# 事件名 -> 中文说明（界面与日志用）
EVENT_LABELS: dict[str, str] = {
    EVENT_GROUP_ADD_ROBOT: "机器人被加入群",
    EVENT_GROUP_DEL_ROBOT: "机器人被移出群",
    EVENT_FRIEND_ADD: "用户添加机器人",
    EVENT_FRIEND_DEL: "用户删除机器人",
    EVENT_GROUP_JOIN_REQUEST: "用户申请加群",
    EVENT_GROUP_MSG_RECEIVE: "群接受主动消息",
    EVENT_GROUP_MSG_REJECT: "群拒绝主动消息",
    EVENT_C2C_MSG_RECEIVE: "用户接受主动消息",
    EVENT_C2C_MSG_REJECT: "用户拒绝主动消息",
    EVENT_GROUP_MEMBER_ADD: "群成员加入",
    EVENT_GROUP_MEMBER_QUIT: "群成员退出",
}


def _parse_timestamp(value: Any) -> int:
    """把 RFC3339 时间字符串解析为 Unix 秒，失败则取当前时间。"""
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
    return int(time.time())


@dataclass
class BotEvent:
    """非消息事件的统一载体（贯穿框架与插件）。

    字段按平台事件体的并集设计，某类事件没有的字段保持 None。
    - group_openid：群事件必有
    - user_openid：成员事件取 member_openid；好友事件取 openid
    - op_member_openid：操作者（机器人入群/退群、消息接收/拒绝）
    """

    event_type: str
    timestamp: int = 0
    group_openid: str | None = None
    user_openid: str | None = None
    op_member_openid: str | None = None
    join_request_id: str | None = None
    username: str | None = None
    apply_source: str | None = None
    verify_info: Any = None
    auto_approved: Any = None
    scene: str | None = None
    scene_param: str | None = None
    raw: Any = None

    def to_payload(self) -> dict:
        """转换为可 JSON 序列化的字典（剔除 raw 原始对象）。"""
        return {
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "group_openid": self.group_openid,
            "user_openid": self.user_openid,
            "op_member_openid": self.op_member_openid,
            "join_request_id": self.join_request_id,
            "username": self.username,
            "apply_source": self.apply_source,
            "verify_info": self.verify_info,
            "auto_approved": self.auto_approved,
            "scene": self.scene,
            "scene_param": self.scene_param,
        }


class BotEventNormalizer:
    """botpy 事件对象 -> BotEvent 转换器。"""

    @staticmethod
    def from_group_member(event: Any, event_type: str) -> BotEvent:
        """GROUP_MEMBER_ADD / GROUP_MEMBER_QUIT。"""
        return BotEvent(
            event_type=event_type,
            timestamp=_parse_timestamp(getattr(event, "timestamp", None)),
            group_openid=getattr(event, "group_openid", None),
            user_openid=getattr(event, "member_openid", None) or getattr(event, "user_openid", None),
            raw=getattr(event, "raw", None),
        )

    @staticmethod
    def from_group_manage(event: Any, event_type: str) -> BotEvent:
        """GROUP_ADD_ROBOT / GROUP_DEL_ROBOT / GROUP_MSG_RECEIVE / GROUP_MSG_REJECT。"""
        return BotEvent(
            event_type=event_type,
            timestamp=_parse_timestamp(getattr(event, "timestamp", None)),
            group_openid=getattr(event, "group_openid", None),
            op_member_openid=getattr(event, "op_member_openid", None),
            raw=getattr(event, "raw", None),
        )

    @staticmethod
    def from_c2c_manage(event: Any, event_type: str) -> BotEvent:
        """FRIEND_ADD / FRIEND_DEL / C2C_MSG_RECEIVE / C2C_MSG_REJECT。"""
        return BotEvent(
            event_type=event_type,
            timestamp=_parse_timestamp(getattr(event, "timestamp", None)),
            user_openid=getattr(event, "openid", None),
            scene=getattr(event, "scene", None),
            scene_param=getattr(event, "scene_param", None),
            raw=getattr(event, "raw", None),
        )

    @staticmethod
    def from_join_request(event: Any) -> BotEvent:
        """GROUP_JOIN_REQUEST（需机器人为群管理员）。"""
        return BotEvent(
            event_type=EVENT_GROUP_JOIN_REQUEST,
            timestamp=_parse_timestamp(getattr(event, "apply_at", None)),
            group_openid=getattr(event, "group_openid", None),
            user_openid=getattr(event, "member_openid", None) or getattr(event, "union_openid", None),
            join_request_id=getattr(event, "join_request_id", None),
            username=getattr(event, "username", None),
            apply_source=getattr(event, "apply_source", None),
            verify_info=getattr(event, "verify_info", None),
            auto_approved=getattr(event, "auto_approved", None),
            raw=getattr(event, "raw", None),
        )
