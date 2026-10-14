"""异步事件总线：解耦消息分发与 WebSocket 推送等订阅方。"""

from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from qqbot.logging import get_logger

log = get_logger("bus")

Handler = Callable[[Any], Awaitable[None]]


class EventBus:
    """极简异步事件总线。

    - subscribe(topic, handler) 订阅主题，返回取消订阅函数
    - publish(topic, event) 依次调用该主题的所有处理器
    - 单个处理器异常不影响其他订阅者（记录日志后继续）
    """

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Handler]] = defaultdict(list)

    def subscribe(self, topic: str, handler: Handler) -> Callable[[], None]:
        """订阅主题，返回取消订阅函数。"""
        self._subscribers[topic].append(handler)

        def unsubscribe() -> None:
            handlers = self._subscribers.get(topic)
            if handlers is not None:
                if handler in handlers:
                    handlers.remove(handler)
                if not handlers:
                    self._subscribers.pop(topic, None)

        return unsubscribe

    async def publish(self, topic: str, event: Any) -> None:
        """发布事件到指定主题。"""
        for handler in list(self._subscribers.get(topic, ())):
            try:
                await handler(event)
            except Exception:
                log.exception("事件处理器执行失败：topic={}", topic)
