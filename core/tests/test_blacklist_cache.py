"""黑名单命中缓存（0.3.32）：每条入站消息的热路径不再读 KV + JSON 反序列化。

命中判定是**高频**：
- dispatcher 对每条非机器人消息调 `hit()`；
- 而黑名单只在页面手动增删，是低频小体量数据。

缓存设计与边界：
- 懒加载（首次 hit 才读一次 KV），构造时不碰存储；
- add/remove 写穿 KV 并同步内存镜像；
- `entries()` 保持原样读 KV、保持插入顺序（公开行为不变）；
- 唯一写入口是 `Blacklist.add/remove`（routes_blacklist.py），不考虑绕过门面直写 KV 的情形。
"""

from qqbot.framework.blacklist import KEY_BLACKLIST, Blacklist


class CountingKV:
    """记录 get/set 次数的假 KV，验证命中路径零存储访问。"""

    def __init__(self, data=None):
        self.data = dict(data or {})
        self.gets = 0
        self.sets = 0

    def get(self, key, default=None):
        self.gets += 1
        return self.data.get(key, default)

    def set(self, key, value):
        self.sets += 1
        self.data[key] = value


def make_bl(data=None):
    bl = Blacklist(None)
    kv = CountingKV(data)
    bl._kv = kv
    return bl, kv


def test_hit_reads_kv_only_once():
    bl, kv = make_bl({KEY_BLACKLIST: ["G1", "U1"]})
    assert bl.hit("U2", "G1") == "G1"
    gets_after_first = kv.gets
    for _ in range(50):
        assert bl.hit("U1", "G1") == "G1"
    assert kv.gets == gets_after_first  # 冷启动那一次之外，零存储访问


def test_hit_prefers_group_then_user():
    """优先级契约不变：先群后人是 0.3.24 起的既有语义。"""
    bl, _ = make_bl({KEY_BLACKLIST: ["G1", "U1"]})
    assert bl.hit("U1", "G1") == "G1"
    assert bl.hit("U1", None) == "U1"
    assert bl.hit("U2", "G2") is None


def test_add_writes_through_and_refreshes_cache():
    bl, kv = make_bl({KEY_BLACKLIST: ["G1"]})
    assert bl.hit("U1", None) is None  # 先把缓存暖起来
    assert bl.add("U1") is True
    assert kv.data[KEY_BLACKLIST] == ["G1", "U1"]  # KV 写穿
    gets = kv.gets
    assert bl.hit("U1", None) == "U1"  # 缓存同步
    assert kv.gets == gets


def test_remove_writes_through_and_refreshes_cache():
    bl, kv = make_bl({KEY_BLACKLIST: ["G1", "U1"]})
    assert bl.hit("U1", None) == "U1"  # 暖缓存
    assert bl.remove("U1") is True
    assert kv.data[KEY_BLACKLIST] == ["G1"]
    assert bl.hit("U1", None) is None


def test_add_duplicate_does_not_write_kv():
    bl, kv = make_bl({KEY_BLACKLIST: ["G1"]})
    assert bl.add("G1") is False
    assert kv.sets == 0


def test_entries_still_reads_kv_and_keeps_order():
    """公开行为不变：entries() 仍读 KV，且保持插入顺序。"""
    bl, kv = make_bl({KEY_BLACKLIST: ["G1", "U1"]})
    assert bl.entries() == ["G1", "U1"]
    assert kv.gets == 1


def test_empty_blacklist_hit_never_reads_again():
    bl, kv = make_bl({})
    assert bl.hit("U1", "G1") is None
    gets = kv.gets
    for _ in range(10):
        assert bl.hit("U2", "G2") is None
    assert kv.gets == gets
