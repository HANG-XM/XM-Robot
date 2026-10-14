"""SQLite 存储初始化与会话管理。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from . import models  # noqa: F401  # 导入以注册所有表

_engine: Engine | None = None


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
