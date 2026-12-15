"""时间戳解析（框架内部唯一实现，0.3.32 合并）。

消息事件（`normalizer.MessageEvent`）与非消息事件（`events.BotEvent`）此前各持
一份逐字相同的 `_parse_timestamp`——时区处理等规则改一处、另一处就会漂移。
统一到这里，两边只保留调用。
"""

import time
from datetime import datetime
from typing import Any


def parse_timestamp(value: Any) -> int:
    """把 RFC3339 时间字符串解析为 Unix 秒，失败则取当前时间。"""
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
    return int(time.time())
