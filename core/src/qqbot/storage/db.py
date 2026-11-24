"""SQLite 存储初始化与会话管理。"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from loguru import logger
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from . import models  # noqa: F401  # 导入以注册所有表

_engine: Engine | None = None

# 旧库缺列的轻量迁移：messages 表新增列（create_all 不会 ALTER 已存在的表）
_MESSAGE_MIGRATIONS: dict[str, str] = {
    "event_type": "VARCHAR DEFAULT ''",
    "message_type": "INTEGER DEFAULT 0",
    "timestamp": "INTEGER DEFAULT 0",
    "direction": "VARCHAR DEFAULT 'in'",
    # 附件 JSON 文本。刻意不给 DEFAULT：NULL 才是「这条消息没有附件」，
    # 给 '' 会让读侧多一种「空串也是空」的分支。
    "media": "TEXT",
    # 黑名单拦截标记。同样不给 DEFAULT：老行 NULL = 当年正常处理过，语义正好；
    # 写侧只在命中黑名单时显式写 1，SQLModel 新建行由字段默认值给 0。
    "blocked": "INTEGER",
    # 作者信息 JSON 文本。不给 DEFAULT：老行 NULL = 入库时还没采集作者信息，
    # 前端读到 None 就退回 openid 截断显示（与「无附件」同一语义分支）。
    "author": "TEXT",
}

# 旧库缺列的轻量迁移：audit_logs 表新增列
_AUDIT_MIGRATIONS: dict[str, str] = {
    # 失败原因。刻意不给 DEFAULT：NULL 才是「这条操作成功了」，
    # 给 '' 会让读侧多一种「空串也算失败」的分支。
    "error": "TEXT",
}


def _ensure_message_columns(engine: Engine) -> None:
    """为旧版 messages 表补充新增列（已存在则跳过），timestamp 用当前时间回填。"""
    from sqlalchemy.exc import OperationalError

    with engine.connect() as conn:
        existing = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(messages)")).fetchall()
        }
        for column, ddl in _MESSAGE_MIGRATIONS.items():
            if column in existing:
                continue
            try:
                conn.execute(text(f"ALTER TABLE messages ADD COLUMN {column} {ddl}"))
                if column == "timestamp":
                    conn.execute(
                        text("UPDATE messages SET timestamp = created_at WHERE timestamp = 0")
                    )
                conn.commit()
            except OperationalError as e:
                # 并发或异常场景：本次跳过，下次启动重试
                logger.warning(
                    "messages 表迁移失败（列 {}），本次跳过、下次启动重试：{}", column, e
                )


def _ensure_audit_columns(engine: Engine) -> None:
    """为旧版 audit_logs 表补充新增列（已存在则跳过）。

    与 messages 同模式：`create_all` 不会 ALTER 已存在的表，老库要靠这里补齐。
    """
    from sqlalchemy.exc import OperationalError

    with engine.connect() as conn:
        existing = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(audit_logs)")).fetchall()
        }
        for column, ddl in _AUDIT_MIGRATIONS.items():
            if column in existing:
                continue
            try:
                conn.execute(text(f"ALTER TABLE audit_logs ADD COLUMN {column} {ddl}"))
                conn.commit()
            except OperationalError as e:
                # 并发或异常场景：本次跳过，下次启动重试
                logger.warning(
                    "audit_logs 表迁移失败（列 {}），本次跳过、下次启动重试：{}", column, e
                )


def _ensure_indexes(engine: Engine) -> None:
    """幂等建索引：messages 表按时间 / 群聚合查询用。老库下次启动自动生效。"""
    statements = (
        "CREATE INDEX IF NOT EXISTS idx_messages_ts ON messages(timestamp)",
        "CREATE INDEX IF NOT EXISTS idx_messages_group ON messages(group_openid)",
    )
    with engine.connect() as conn:
        for sql in statements:
            conn.execute(text(sql))
        conn.commit()


def init_db(path: str | Path) -> Engine:
    """初始化 SQLite 引擎并创建所有表，返回引擎实例。"""
    global _engine
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    _engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    SQLModel.metadata.create_all(_engine)
    _ensure_message_columns(_engine)
    _ensure_audit_columns(_engine)
    _ensure_indexes(_engine)
    return _engine


def get_engine() -> Engine:
    """获取当前引擎，未初始化时报错。"""
    if _engine is None:
        raise RuntimeError("数据库尚未初始化，请先调用 init_db()")
    return _engine


@contextmanager
def get_session() -> Iterator[Session]:
    """会话上下文管理器：with get_session() as session: ..."""
    with Session(get_engine()) as session:
        yield session
