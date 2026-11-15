"""SQLModel 数据模型定义。"""

import time

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel


def _now() -> int:
    """当前 Unix 时间戳（秒）。"""
    return int(time.time())


class User(SQLModel, table=True):
    """用户表：以 openid 为主键。

    不同 Bot 下同一用户的 openid 不同，存储层无需跨 Bot 关联。
    """

    __tablename__ = "users"

    openid: str = Field(primary_key=True)
    union_openid: str | None = None
    nickname: str | None = None
    created_at: int = Field(default_factory=_now)
    updated_at: int = Field(default_factory=_now)


class Group(SQLModel, table=True):
    """群表：以 group_openid 为主键。"""

    __tablename__ = "groups"

    group_openid: str = Field(primary_key=True)
    created_at: int = Field(default_factory=_now)
    updated_at: int = Field(default_factory=_now)


class KVStore(SQLModel, table=True):
    """键值存储：namespace + key 复合主键，value 以 JSON 文本存放。"""

    __tablename__ = "kv_store"

    namespace: str = Field(primary_key=True)
    key: str = Field(primary_key=True)
    value: str = ""
    updated_at: int = Field(default_factory=_now)


class ActiveMsgCounter(SQLModel, table=True):
    """主动消息每日计数：target_id + scene + date 复合主键。

    scene 取值：c2c（单聊）/ group（群聊）；date 格式 YYYY-MM-DD。
    """

    __tablename__ = "active_msg_counter"

    target_id: str = Field(primary_key=True)
    scene: str = Field(primary_key=True)
    date: str = Field(primary_key=True)
    count: int = 0
    updated_at: int = Field(default_factory=_now)


class AuditLog(SQLModel, table=True):
    """审计日志：记录敏感操作（如主动消息发送、插件变更）。"""

    __tablename__ = "audit_logs"

    id: int | None = Field(default=None, primary_key=True)
    action: str
    scene: str | None = None
    target_id: str | None = None
    detail: str = ""  # JSON 文本
    created_at: int = Field(default_factory=_now)


class Message(SQLModel, table=True):
    """消息记录表：供存储清理 API 与前端历史回填（/api/messages/recent）使用。"""

    __tablename__ = "messages"

    id: int | None = Field(default=None, primary_key=True)
    msg_id: str | None = None
    event_type: str = ""  # 事件类型，如 GROUP_AT_MESSAGE_CREATE
    user_openid: str | None = None
    group_openid: str | None = None
    content: str = ""
    message_type: int = 0
    # 附件（图片/文件/语音/视频）的 JSON 数组文本，None = 无附件或老数据。
    # 平台把附件放在消息对象的 attachments 里、正文 content 往往是空串，
    # 只存 content 会让这类消息在消息流里变成空气泡（0.3.22 前就是这个状态）。
    # 结构见 normalizer._media_list：content_type / url / filename / width / height / size。
    media: str | None = None
    # 消息方向：in = 收到的（dispatcher 写入），out = 发出的（sender 成功出口写入）。
    # 老库经 _ensure_message_columns 补列时 DEFAULT 'in' —— 现存行全部是收到的，语义正好。
    direction: str = Field(default="in")
    timestamp: int = Field(default_factory=_now)  # 消息事件时间戳（秒）
    created_at: int = Field(default_factory=_now)  # 入库时间戳（秒）


class CommandStat(SQLModel, table=True):
    """命令使用统计：plugin + command 唯一，命中一次 count+1（dispatcher 单点计数）。"""

    __tablename__ = "command_stats"
    __table_args__ = (
        UniqueConstraint("plugin", "command", name="uq_command_stats_plugin_command"),
    )

    id: int | None = Field(default=None, primary_key=True)
    plugin: str
    command: str
    count: int = 0
    last_used_at: int = Field(default_factory=_now)
