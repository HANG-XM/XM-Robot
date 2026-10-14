"""键值存储：面向插件的命名空间 KV 读写（value 以 JSON 存放）。"""

import json
import time
from typing import Any

from qqbot.storage import models
from qqbot.storage.db import get_session


class KVStore:
    """插件级键值存储。

    storage 参数为 qqbot.storage.db 模块（提供 get_session）。
    """

    def __init__(self, namespace: str, storage: Any) -> None:
        self.namespace = namespace
        self._storage = storage

    def get(self, key: str, default: Any = None) -> Any:
        """读取键值，不存在返回 default；value 非合法 JSON 时返回原始文本。"""
        with self._storage.get_session() as session:
            row = session.get(models.KVStore, (self.namespace, key))
            if row is None:
                return default
            try:
                return json.loads(row.value)
            except (json.JSONDecodeError, TypeError):
                return row.value

    def set(self, key: str, value: Any) -> None:
        """写入键值（JSON 序列化）。"""
        text = json.dumps(value, ensure_ascii=False)
        with self._storage.get_session() as session:
            row = session.get(models.KVStore, (self.namespace, key))
            if row is None:
                row = models.KVStore(namespace=self.namespace, key=key, value=text)
            else:
                row.value = text
                row.updated_at = int(time.time())
            session.add(row)
            session.commit()

    def delete(self, key: str) -> bool:
        """删除键值，返回是否存在。"""
        with self._storage.get_session() as session:
            row = session.get(models.KVStore, (self.namespace, key))
            if row is None:
                return False
            session.delete(row)
            session.commit()
            return True
