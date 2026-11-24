"""消息事件标准化：把 botpy 原始消息对象转换为统一的 MessageEvent。"""

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any

EVENT_C2C = "C2C_MESSAGE_CREATE"
EVENT_GROUP_AT = "GROUP_AT_MESSAGE_CREATE"
EVENT_GROUP = "GROUP_MESSAGE_CREATE"


def scene_from_event_type(event_type: str, group_openid: str | None = None) -> str:
    """按事件类型判定消息场景（框架内唯一权威规则）。

    event_type 缺失（旧库迁移出的历史行为空串）时，退回 group_openid 兜底。
    """
    if event_type in (EVENT_GROUP_AT, EVENT_GROUP):
        return "group"
    if event_type == EVENT_C2C:
        return "c2c"
    return "group" if group_openid else "c2c"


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


def _media_list(message: Any) -> list[dict] | None:
    """把附件对象列表转换为可序列化的字典列表。"""
    attachments = getattr(message, "attachments", None)
    if not attachments:
        return None
    return [
        {
            "content_type": getattr(a, "content_type", None),
            "url": getattr(a, "url", None),
            "filename": getattr(a, "filename", None),
            "width": getattr(a, "width", None),
            "height": getattr(a, "height", None),
            "size": getattr(a, "size", None),
        }
        for a in attachments
    ]


def dump_media(media: list[dict] | None) -> str | None:
    """附件列表 -> messages.media 列的 JSON 文本；无附件返回 None。

    只留非 None 的字段：同一条消息里不同附件给的字段并不齐（图片带
    width/height，文件不带），全量塞进去只换回来一堆 null。
    """
    if not media:
        return None
    cleaned = [{k: v for k, v in item.items() if v is not None} for item in media]
    return json.dumps(cleaned, ensure_ascii=False)


def load_media(raw: str | None) -> list[dict] | None:
    """messages.media 列 JSON 文本 -> 附件列表；读不懂就返回 None，绝不抛。

    库里可能躺着半截 JSON（写库中断）或非数组值。为了一个附件坏掉就让
    整条消息渲染失败不划算 —— 前端拿到 None 会退回「[媒体消息]」占位。
    """
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, list) else None


def dump_author(author: dict | None) -> str | None:
    """author 字典 -> JSON 文本（messages.author 列）。

    整个字典原样序列化（剔除 None 值），不做白名单裁剪：官方 20261116 起在
    author 里持续加字段（member_nickname、头像…），裁剪会漏新字段。
    无作者信息返回 None（出站消息 / 老数据同义）。
    """
    if not author or not isinstance(author, dict):
        return None
    cleaned = {k: v for k, v in author.items() if v is not None}
    if not cleaned:
        return None
    return json.dumps(cleaned, ensure_ascii=False)


def load_author(raw: str | None) -> dict | None:
    """messages.author 列 JSON 文本 -> author 字典；读不懂就返回 None，绝不抛。

    同 load_media：一条消息的作者信息坏掉，不该让整条消息渲染失败。
    """
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _author_dict(message: Any, fallback_openid: str) -> dict:
    """优先取原始事件体中的 author 字典，兜底用 openid 构造。"""
    raw = getattr(message, "raw", None) or {}
    raw_author = raw.get("author") if isinstance(raw, dict) else None
    if isinstance(raw_author, dict) and raw_author:
        return raw_author
    return {"openid": fallback_openid}


def _split_mentions(message: Any) -> tuple[list[str] | None, list[str] | None]:
    """把 mentions 拆成 (人类 openid 列表, 机器人 openid 列表)。

    群禁言等管理场景需要定位「被 @ 的人」；平台在
    GROUP_AT_MESSAGE_CREATE / GROUP_MESSAGE_CREATE 事件体里带 mentions。

    平台在 User 结构里给了 `bot: bool`。**没有这个字段的项按人类处理**
    （保守：宁可少剥一个 @，也不要把真人 @ 当机器人剥掉）。机器人一项
    都不识别时，dispatcher 会退回「不在 mentions 里就是机器人」的判定。
    """
    mentions = getattr(message, "mentions", None)
    if not mentions:
        return None, None
    humans: list[str] = []
    bots: list[str] = []
    for u in mentions:
        oid = getattr(u, "member_openid", None) or getattr(u, "id", None)
        if not oid:
            continue
        if getattr(u, "bot", None) is True:
            bots.append(oid)
        else:
            humans.append(oid)
    return humans or None, bots or None


@dataclass
class MessageEvent:
    """标准化后的消息事件，贯穿框架与插件体系。

    message_scene 取值："c2c" / "group"，决定被动回复参数与发送通道。
    """

    id: str
    event_type: str
    timestamp: int
    user_openid: str
    group_openid: str | None = None
    msg_id: str = ""
    content: str = ""
    message_type: int = 0
    media: list[dict] | None = None
    author: dict | None = None
    mentions: list[str] | None = None
    bot_mentions: list[str] | None = None
    at_bot: bool = False
    message_scene: str = "c2c"
    # 被黑名单拦下：dispatcher 照常入库（供消息流展示），但**不进总线、不匹配命令**。
    # 订阅 message.received 的插件永远看不到它；只有 message.blocked 的订阅方（前端推送）能看到。
    blocked: bool = False
    raw: Any = None

    def to_payload(self) -> dict:
        """转换为可 JSON 序列化的字典（剔除 raw 原始对象）。"""
        return {
            "id": self.id,
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "user_openid": self.user_openid,
            "group_openid": self.group_openid,
            "msg_id": self.msg_id,
            "content": self.content,
            "message_type": self.message_type,
            "media": self.media,
            "author": self.author,
            "mentions": self.mentions,
            "bot_mentions": self.bot_mentions,
            "at_bot": self.at_bot,
            "message_scene": self.message_scene,
            "blocked": self.blocked,
        }


class EventNormalizer:
    """botpy 消息对象 -> MessageEvent 转换器。"""

    @staticmethod
    def from_c2c(message: Any) -> MessageEvent:
        """C2C_MESSAGE_CREATE：user_openid 取 author.user_openid。"""
        openid = getattr(message.author, "user_openid", None) or ""
        return MessageEvent(
            id=getattr(message, "event_id", None) or "",
            event_type=EVENT_C2C,
            timestamp=_parse_timestamp(getattr(message, "timestamp", None)),
            user_openid=openid,
            group_openid=None,
            msg_id=message.id or "",
            content=message.content or "",
            message_type=getattr(message, "message_type", None) or 0,
            media=_media_list(message),
            author=_author_dict(message, openid),
            message_scene="c2c",
            raw=message,
        )

    @staticmethod
    def from_group_at(message: Any) -> MessageEvent:
        """GROUP_AT_MESSAGE_CREATE：user_openid 取 author.member_openid。"""
        return EventNormalizer._from_group(message, EVENT_GROUP_AT)

    @staticmethod
    def from_group(message: Any) -> MessageEvent:
        """GROUP_MESSAGE_CREATE（群消息全量模式）：与群@消息同构。"""
        return EventNormalizer._from_group(message, EVENT_GROUP)

    @staticmethod
    def _from_group(message: Any, event_type: str) -> MessageEvent:
        openid = getattr(message.author, "member_openid", None) or ""
        humans, bots = _split_mentions(message)
        return MessageEvent(
            id=getattr(message, "event_id", None) or "",
            event_type=event_type,
            timestamp=_parse_timestamp(getattr(message, "timestamp", None)),
            user_openid=openid,
            group_openid=getattr(message, "group_openid", None) or "",
            msg_id=message.id or "",
            content=message.content or "",
            message_type=getattr(message, "message_type", None) or 0,
            media=_media_list(message),
            author=_author_dict(message, openid),
            mentions=humans,
            bot_mentions=bots,
            message_scene="group",
            raw=message,
        )
