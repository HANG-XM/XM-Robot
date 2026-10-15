"""日志模块：基于 loguru 的统一日志配置。

日志输出到控制台（stderr，避免污染 stdout 的握手信息）与 data/logs/qqbot-{date}.log。
"""

import itertools
import sys
from collections import deque
from pathlib import Path

from loguru import logger
from loguru._logger import Logger

_LOG_DIR = Path("data/logs")

# 内存环形缓冲：/ws/logs 连接建立时回填，覆盖控制台同级别的全部日志
_LOG_BUFFER: deque[dict] = deque(maxlen=500)
_LOG_SEQ = itertools.count(1)
_publish_hook = None  # 由 attach_bus 设置


def _record_sink(message) -> None:
    """缓冲 sink：唯一生成日志记录的地方（含自增 seq）。"""
    record = message.record
    payload = {
        "seq": next(_LOG_SEQ),
        "time": record["time"].strftime("%Y-%m-%d %H:%M:%S"),
        "level": record["level"].name,
        "name": record["extra"].get("name", "app"),
        "message": record["message"],
    }
    _LOG_BUFFER.append(payload)
    hook = _publish_hook
    if hook is not None:
        hook(payload)


def log_snapshot() -> list[dict]:
    """当前缓冲快照（按时间升序），供 /ws/logs 连接时回填。"""
    return list(_LOG_BUFFER)


# 控制台格式：<时间> | <级别> | <模块> | <消息>
_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{extra[name]}</cyan> | "
    "{message}"
)


def setup_logging(level: str = "INFO") -> None:
    """初始化日志：控制台 + 按日期滚动文件。"""
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    logger.remove()
    # 未绑定 name 的日志默认显示为 app
    logger.configure(extra={"name": "app"})
    logger.add(sys.stderr, level=level.upper(), format=_FORMAT)
    logger.add(
        _LOG_DIR / "qqbot-{time:YYYY-MM-DD}.log",
        level=level.upper(),
        rotation="00:00",  # 每天零点切换新文件
        retention="7 days",  # 保留最近 7 天
        compression="zip",  # 旧日志压缩
        encoding="utf-8",
        format=_FORMAT,
    )
    # 缓冲 sink 必须在 logger.remove() 之后追加：main() 会调用 setup_logging()
    # 两次（默认 INFO + 按配置重建），第二次 remove 后仍需重建缓冲
    logger.add(_record_sink, level=level.upper(), format="{message}")


def get_logger(name: str) -> Logger:
    """返回绑定模块名的 logger，格式中的 <模块> 即该 name。"""
    return logger.bind(name=name)


def attach_bus(bus, loop) -> None:
    """把日志记录转发到事件总线（topic: log.record），供 /ws/logs 推送。

    记录由 _record_sink 统一生成（含 seq）；本函数只挂转发钩子。
    sink 运行在任意线程，通过 loop.call_soon_threadsafe 回到事件循环发布。
    """
    import asyncio

    def _forward(payload: dict) -> None:
        def _publish() -> None:
            asyncio.create_task(bus.publish("log.record", payload))

        try:
            loop.call_soon_threadsafe(_publish)
        except RuntimeError:
            pass  # 循环已关闭（退出阶段）

    global _publish_hook
    _publish_hook = _forward
