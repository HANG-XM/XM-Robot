"""框架级黑名单：页面上手动添加的群 openid / 用户 openid。

命中的消息**只入库备查、不处理**：不建回复上下文、不进总线、不匹配命令
（0.3.24 起；此前是连库都不写，消息流里一片死寂，分不清「被拦了」还是
「框架挂了」）。入库时打 `messages.blocked = 1`，消息流据此画成灰色虚线的
「已拉黑 · 未处理」，事件只发 `message.blocked`（前端推送订阅），
订阅 `message.received` 的插件永远收不到。
只在**首次**命中时回一条被动提醒（「已被拉黑」），之后静默忽略。

存储走 KV（namespace="framework"，key="blacklist" / "blacklist_notified"），
不建新表：黑名单是小体量、无关联查询的纯字符串列表，KV 足够；
「已提醒」状态同样落 KV，**重启后不会重复提醒**。
"""

from typing import Any

from qqbot.logging import get_logger
from qqbot.storage.kv import KVStore

log = get_logger("blacklist")

# KV 键名（namespace 固定 "framework"）
KEY_BLACKLIST = "blacklist"
KEY_NOTIFIED = "blacklist_notified"


class Blacklist:
    """黑名单与首次提醒状态的读写门面。storage 参数为 qqbot.storage.db 模块。"""

    def __init__(self, storage: Any) -> None:
        self._kv = KVStore("framework", storage)
        # 命中判定的内存镜像（0.3.32）：hit() 在**每条入站消息**上调用，
        # 而黑名单只在页面手动增删。懒加载一次 KV，之后走 O(1) set 查询；
        # add/remove 写穿 KV 时同步刷新。entries() 仍读 KV，行为不变。
        self._hit_set: set[str] | None = None

    def _hit_set_now(self) -> set[str]:
        if self._hit_set is None:
            self._hit_set = set(self.entries())
        return self._hit_set

    # ---------- 列表管理 ----------

    def entries(self) -> list[str]:
        value = self._kv.get(KEY_BLACKLIST, [])
        return [str(x) for x in value] if isinstance(value, list) else []

    def add(self, oid: str) -> bool:
        """加入黑名单；已存在返回 False。"""
        oid = oid.strip()
        if not oid:
            return False
        items = self.entries()
        if oid in items:
            return False
        items.append(oid)
        self._kv.set(KEY_BLACKLIST, items)
        self._hit_set = set(items)
        log.info("黑名单新增：{}（共 {} 条）", oid, len(items))
        return True

    def remove(self, oid: str) -> bool:
        """移出黑名单；不存在返回 False。移出时顺带清掉「已提醒」标记，
        再次拉黑时视为新的首次（会再提醒一次）。"""
        items = self.entries()
        if oid not in items:
            return False
        items.remove(oid)
        self._kv.set(KEY_BLACKLIST, items)
        self._hit_set = set(items)
        notified = self._notified()
        if oid in notified:
            notified.remove(oid)
            self._kv.set(KEY_NOTIFIED, notified)
        log.info("黑名单移除：{}（剩 {} 条）", oid, len(items))
        return True

    # ---------- 命中判定与首次提醒 ----------

    def hit(self, user_openid: str | None, group_openid: str | None) -> str | None:
        """返回命中的黑名单 id（先查群、再查人），未命中返回 None。

        走内存镜像，不再每条消息开一次 SQLite session + JSON 反序列化。
        """
        items = self._hit_set_now()
        if group_openid and group_openid in items:
            return group_openid
        if user_openid and user_openid in items:
            return user_openid
        return None

    def consume_notify(self, oid: str) -> bool:
        """是否需要发首次提醒：是则记下「已提醒」并返回 True，此后对该 id 恒为 False。"""
        notified = self._notified()
        if oid in notified:
            return False
        notified.append(oid)
        self._kv.set(KEY_NOTIFIED, notified)
        return True

    def _notified(self) -> list[str]:
        value = self._kv.get(KEY_NOTIFIED, [])
        return [str(x) for x in value] if isinstance(value, list) else []
