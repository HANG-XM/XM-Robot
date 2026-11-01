"""主动消息记账：成功后写 messages(direction=out) + 广播 message.sent。

补这条链之前，主动消息发出去只在 `active_msg_counter` 上留一个额度计数 ——
消息到了用户手机，消息流页面和日志页面却一个字都没有，用户会怀疑到底发没发。

这里钉住的口径与 `MessageSender._record_sent` 完全一致：
- **成功才记账**：平台拒绝（40034102）、发送抛错都不写；
- `result is None` 也不写 —— botpy 的 `_http.request` 超时/连接重置会静默返回
  None，此时是否送达未知，写一行 out 会让消息流显示一条「可能没到」的消息；
- 库行字段与 `models.Message` 一一对应；`message_scene` 只进广播不进库
  （messages 表没有这一列，前端回填时按 group_openid 现推）；
- 写库/广播失败只 warning，发送结果原样返回。
"""

import asyncio

import pytest
from botpy.errors import ApiError
from sqlmodel import select

from qqbot.framework.active_service import ActiveMessageService
from qqbot.framework.errors import ActivePermissionError
from qqbot.storage import db as storage_db
from qqbot.storage import models

_UNSET = object()


class FakeApi:
    """假 BotAPI：记录调用参数；result 用哨兵区分「没配」与「显式 None」。"""

    def __init__(self, result=_UNSET, error=None):
        self.result = {"id": "M-OK"} if result is _UNSET else result
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    async def post_group_message(self, **kw):
        self.calls.append(("group", kw))
        if self.error is not None:
            raise self.error
        return self.result

    async def post_c2c_message(self, **kw):
        self.calls.append(("c2c", kw))
        if self.error is not None:
            raise self.error
        return self.result


class FakeBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    async def publish(self, topic, payload):
        self.events.append((topic, payload))


class BrokenMessage:
    """Message(**row) 必炸：只让「记账写库」失败，不影响额度读库（那步在前）。"""

    def __init__(self, **kw):
        raise RuntimeError("db down")


@pytest.fixture
def probe_db(tmp_path):
    storage_db.init_db(tmp_path / "probe.db")


def _sent(bus):
    """只取 message.sent —— 失败路径上 bus 还会有 notify（active_forbidden）。"""
    return [e for e in bus.events if e[0] == "message.sent"]


def _service(api, bus=None):
    """每个测试用独立实例：Semaphore/Lock 不跨事件循环复用。"""
    svc = ActiveMessageService(api=api, storage=storage_db)
    svc._relation_interval = 0.0  # 单关系间隔不影响本组用例
    svc.set_bus(bus)
    return svc


def _rows():
    with storage_db.get_session() as session:
        return session.exec(select(models.Message).order_by(models.Message.id)).all()


# ---------- 群聊 / 单聊 ----------

def test_send_group_records_out_row(probe_db):
    api, bus = FakeApi(), FakeBus()
    asyncio.run(_service(api, bus).send_group("G1", "晚间签到提醒", msg_type=2))

    rows = _rows()
    assert len(rows) == 1
    row = rows[0]
    assert row.direction == "out"
    assert row.message_type == 2          # 用调用方传入的值，不是硬编码
    assert row.content == "晚间签到提醒"
    assert row.group_openid == "G1"
    assert row.user_openid is None
    assert row.event_type == ""
    assert row.msg_id == ""               # 主动消息没有可复用的触发 msg_id
    assert row.timestamp > 0


def test_send_c2c_records_user_openid(probe_db):
    asyncio.run(_service(FakeApi(), FakeBus()).send_c2c("U1", "你好"))

    row = _rows()[0]
    assert row.user_openid == "U1"
    assert row.group_openid is None
    assert row.message_type == 0          # 默认文本


def test_message_type_defaults_to_text(probe_db):
    """不传 msg_type 时主动消息是文本（0），不能被记成 markdown/媒体。"""
    asyncio.run(_service(FakeApi(), FakeBus()).send_group("G1", "hi"))
    assert _rows()[0].message_type == 0


# ---------- 广播 ----------

def test_broadcasts_message_sent_with_scene(probe_db):
    api, bus = FakeApi(), FakeBus()
    asyncio.run(_service(api, bus).send_group("G1", "hi"))

    assert len(bus.events) == 1
    topic, payload = bus.events[0]
    assert topic == "message.sent"
    # 场景字段只服务前端实时过滤（messages 表没有这一列）
    assert payload["message_scene"] == "group"
    assert payload["direction"] == "out"
    assert payload["group_openid"] == "G1"
    assert "message_scene" not in models.Message.model_fields


def test_c2c_broadcast_scene(probe_db):
    bus = FakeBus()
    asyncio.run(_service(FakeApi(), bus).send_c2c("U1", "hi"))
    assert bus.events[0][1]["message_scene"] == "c2c"


# ---------- 失败 / 未知结果不记账 ----------

def test_platform_forbidden_records_nothing(probe_db):
    api = FakeApi(error=ApiError("主动消息无权限", 40034102))
    bus = FakeBus()
    with pytest.raises(ActivePermissionError):
        asyncio.run(_service(api, bus).send_group("G1", "hi"))

    assert _rows() == []
    assert _sent(bus) == []  # notify 通知照发（40034102 要让用户知道），但不算消息
    # 额度计数在发送之后，失败时不递增（次日复核不会凭空少一次）
    assert _service(api, bus).get_quota()["items"] == []


def test_timeout_unknown_result_not_recorded(probe_db):
    """botpy 超时静默返回 None：不知道到没到，就不该在消息流里留一行。"""
    api, bus = FakeApi(result=None), FakeBus()
    asyncio.run(_service(api, bus).send_group("G1", "hi"))

    assert _rows() == []
    assert _sent(bus) == []
    # 额度已经按「平台侧发送了一次」计过 —— 这是既有行为，记账不参与额度判定
    items = _service(api, bus).get_quota()["items"]
    assert [(i["target_id"], i["count"]) for i in items] == [("G1", 1)]


# ---------- wakeup ----------

def test_wakeup_records_c2c_row(probe_db):
    bus = FakeBus()
    asyncio.run(_service(FakeApi(), bus).wakeup("U1", "召回一下"))

    row = _rows()[0]
    assert row.direction == "out"
    assert row.user_openid == "U1"
    assert row.group_openid is None
    assert row.content == "召回一下"
    assert row.message_type == 0
    assert bus.events[0][1]["message_scene"] == "c2c"


def test_wakeup_failure_records_nothing(probe_db):
    api = FakeApi(error=ApiError("召回间隔不足", 40034122))
    bus = FakeBus()
    from qqbot.framework.errors import WakeupIntervalError

    with pytest.raises(WakeupIntervalError):
        asyncio.run(_service(api, bus).wakeup("U1", "x"))
    assert _rows() == [] and _sent(bus) == []


# ---------- 副作用失败不影响发送 ----------

def test_db_failure_does_not_break_send(probe_db, monkeypatch):
    """写库炸了：发送结果照常返回，广播仍尝试（两个副作用互相独立）。"""
    import qqbot.framework.active_service as active_mod

    monkeypatch.setattr(active_mod.models, "Message", BrokenMessage)

    api, bus = FakeApi(), FakeBus()
    result = asyncio.run(_service(api, bus).send_group("G1", "hi"))

    assert result == {"id": "M-OK"}
    assert api.calls[0][1]["content"] == "hi"
    assert len(_sent(bus)) == 1  # 写库失败没有连坐广播


def test_bus_failure_does_not_break_send(probe_db):
    """广播炸了：库照样写进去，发送照常返回。"""

    class BrokenBus:
        async def publish(self, topic, payload):
            raise RuntimeError("bus down")

    api = FakeApi()
    svc = ActiveMessageService(api=api, storage=storage_db)
    svc._relation_interval = 0.0
    svc.set_bus(BrokenBus())

    assert asyncio.run(svc.send_group("G1", "hi")) == {"id": "M-OK"}
    assert len(_rows()) == 1


def test_no_bus_configured_still_records(probe_db):
    """bus 未注入（测试/无总线环境）时不能因为 publish 抛 AttributeError。"""
    asyncio.run(_service(FakeApi(), bus=None).send_group("G1", "hi"))
    assert len(_rows()) == 1
