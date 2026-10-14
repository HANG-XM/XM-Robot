"""日志模块：基于 loguru 的统一日志配置。

日志输出到控制台（stderr，避免污染 stdout 的握手信息）与 data/logs/qqbot-{date}.log。
"""

import sys
from pathlib import Path

from loguru import logger
from loguru._logger import Logger

_LOG_DIR = Path("data/logs")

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


def get_logger(name: str) -> Logger:
    """返回绑定模块名的 logger，格式中的 <模块> 即该 name。"""
    return logger.bind(name=name)


def attach_bus(bus, loop) -> None:
    """把 loguru 记录桥接到事件总线（topic: log.record），供 /ws/logs 推送。

    sink 运行在任意线程，通过 loop.call_soon_threadsafe 回到事件循环发布。
    """
    import asyncio

    def _sink(message) -> None:
        record = message.record
        payload = {
            "time": record["time"].strftime("%Y-%m-%d %H:%M:%S"),
            "level": record["level"].name,
            "name": record["extra"].get("name", "app"),
            "message": record["message"],
        }

        def _publish() -> None:
            asyncio.create_task(bus.publish("log.record", payload))

        try:
            loop.call_soon_threadsafe(_publish)
        except RuntimeError:
            pass  # 循环已关闭（退出阶段）

    logger.add(_sink, level="DEBUG", format="{message}")
