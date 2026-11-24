"""消息检索与导出：/api/messages 分页过滤 + /api/messages/export CSV。

- 过滤：direction / user_openid / group_openid / 时间区间 / 关键词可独立可组合
- 关键词按字面匹配（% 和 _ 不是通配符）
- 排序：timestamp + id 双键，同秒消息 asc/desc 互为镜像、次序稳定
- CSV：特殊字符往返无损、UTF-8 BOM、超行数上限拒绝
"""

import asyncio
import csv
import io

import pytest
from sqlmodel import select

from qqbot.api import routes_messages
from qqbot.api.routes_messages import export_messages, recent_messages, search_messages
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models


@pytest.fixture
def db(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    yield
    storage_db._engine = before


def _insert(**kw) -> storage_models.Message:
    with storage_db.get_session() as session:
        m = storage_models.Message(**kw)
        session.add(m)
        session.commit()
        session.refresh(m)
        return m


def _insert_n(n: int, ts: int = 1000, **kw) -> list[storage_models.Message]:
    return [_insert(timestamp=ts, **kw) for _ in range(n)]


def _search(**kw) -> dict:
    """直接调用路由函数：FastAPI 的 Query 默认值不会被解析，须显式传 None。"""
    args = dict(
        page=1,
        page_size=50,
        direction=None,
        user_openid=None,
        group_openid=None,
        keyword=None,
        start_ts=None,
        end_ts=None,
        order="desc",
    )
    args.update(kw)
    return asyncio.run(search_messages(**args))


def _export(**kw):
    args = dict(
        direction=None,
        user_openid=None,
        group_openid=None,
        keyword=None,
        start_ts=None,
        end_ts=None,
    )
    args.update(kw)
    return asyncio.run(export_messages(**args))


# ---------- 分页 ----------


def test_pagination_total_and_pages(db):
    rows = _insert_n(7)
    r1 = _search(page=1, page_size=3)
    assert r1["total"] == 7 and r1["page"] == 1 and r1["page_size"] == 3
    assert len(r1["items"]) == 3
    r3 = _search(page=3, page_size=3)
    assert len(r3["items"]) == 1
    assert r3["items"][0]["msg_id"] == rows[0].msg_id or r3["items"][0]["content"] == rows[0].content
    beyond = _search(page=99, page_size=3)
    assert beyond["items"] == [] and beyond["total"] == 7


# ---------- 过滤 ----------


def _seed_filters():
    _insert(direction="in", user_openid="U1", group_openid="G1", content="你好世界", timestamp=100)
    _insert(direction="out", user_openid="U1", group_openid="G1", content="发出消息", timestamp=200)
    _insert(direction="in", user_openid="U2", group_openid=None, content="单聊内容", timestamp=300)
    _insert(direction="in", user_openid="U3", group_openid="G2", content="另一群消息", timestamp=400)


def test_filter_direction_user_group(db):
    _seed_filters()
    assert _search(direction="out")["total"] == 1
    assert _search(user_openid="U2")["total"] == 1
    assert _search(group_openid="G1")["total"] == 2
    # 群聊条件不过滤单聊行（group_openid 为 None 不等于 G1）
    items = _search(group_openid="G1")["items"]
    assert all(i["group_openid"] == "G1" for i in items)


def test_filter_time_range_inclusive(db):
    _seed_filters()
    # 闭区间：边界值命中
    assert _search(start_ts=200, end_ts=300)["total"] == 2
    assert _search(start_ts=100, end_ts=100)["total"] == 1
    assert _search(start_ts=500)["total"] == 0


def test_filter_combination(db):
    _seed_filters()
    r = _search(direction="in", group_openid="G1", keyword="你好")
    assert r["total"] == 1 and r["items"][0]["content"] == "你好世界"
    r = _search(direction="in", group_openid="G1", keyword="单聊")
    assert r["total"] == 0, "组合过滤应取交集"


# ---------- 关键词字面匹配 ----------


def test_keyword_literal_percent_underscore(db):
    _insert(content="100% 完成")
    _insert(content="user_name 字段")
    _insert(content="user_字段")
    _insert(content="普通消息")
    # % 和 _ 不做转义的话是 LIKE 通配符，会匹配全部
    assert _search(keyword="100%")["total"] == 1
    assert _search(keyword="user_name")["total"] == 1
    assert _search(keyword="%")["total"] == 1
    assert _search(keyword="_")["total"] == 2, "字面下划线（非通配符）应只命中含 _ 的行"
    assert _search(keyword="_字段")["total"] == 1


# ---------- 排序 ----------


def test_order_asc_desc_mirror_stable_ids(db):
    # 同一 timestamp 的多条消息：id 次序必须稳定，asc/desc 互为镜像
    for i in range(3):
        _insert(content=f"m{i}", timestamp=1000)
    _insert(content="x1", timestamp=2000)
    _insert(content="x2", timestamp=2000)
    asc = _search(order="asc", page_size=200)["items"]
    desc = _search(order="desc", page_size=200)["items"]
    asc_ids = [r["timestamp"] for r in asc]
    assert asc_ids == sorted(asc_ids)
    same_ts = [r["content"] for r in asc if r["timestamp"] == 1000]
    assert same_ts == ["m0", "m1", "m2"], "同秒内应按 id 升序"
    assert [r["timestamp"] for r in desc] == sorted(asc_ids, reverse=True)
    assert list(reversed(desc)) == asc, "asc/desc 应互为镜像"


# ---------- recent 回归（重构后共用 _message_item） ----------


def test_recent_shape_unchanged(db):
    _insert(content="老消息", timestamp=100)
    _insert(content="新消息", timestamp=200)
    r = asyncio.run(recent_messages(limit=10))
    assert r["count"] == 2
    assert r["messages"][0]["content"] == "老消息", "recent 仍按时间升序返回"
    assert set(r["messages"][0].keys()) == {
        "msg_id",
        "event_type",
        "user_openid",
        "group_openid",
        "content",
        "message_type",
        "media",
        # 0.3.28：作者信息 dict（昵称/头像），老行 None → 前端退 openid
        "author",
        "direction",
        "message_scene",
        # 0.3.24：黑名单拦截标记（True = 只入库不处理），前端据此画虚线气泡
        "blocked",
        "timestamp",
    }
    assert r["messages"][0]["media"] is None, "无附件的行 media 必须是 None（不是空列表）"


# ---------- CSV 导出 ----------


async def _export_body(resp):
    return b"".join([chunk async for chunk in resp.body_iterator])


def test_csv_roundtrip_special_chars_and_bom(db):
    content = '带,逗号 "引号" 换行\n第二行 **markdown** 🎉'
    m = _insert(content=content, direction="in", user_openid="U9", group_openid="G9",
                msg_id="MSG-9", message_type=1, timestamp=12345)
    resp = _export()
    payload = asyncio.run(_export_body(resp))
    assert payload.startswith(b"\xef\xbb\xbf"), "必须带 UTF-8 BOM"
    text = payload[3:].decode("utf-8")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert len(rows) == 2, "表头 + 1 条数据"
    assert rows[0] == [
        "id", "timestamp", "direction", "scene", "message_type",
        "user_openid", "group_openid", "msg_id", "content",
    ]
    data = rows[1]
    assert data[0] == str(m.id)
    assert data[1] == "12345"
    assert data[2] == "in"
    assert data[3] in ("group", "c2c"), "scene 列应为群聊/单聊值"
    assert data[4] == "1"
    assert data[5] == "U9"
    assert data[6] == "G9"
    assert data[7] == "MSG-9"
    assert data[8] == content, "特殊字符（逗号/引号/换行/emoji）必须往返无损"


def test_csv_respects_filters_and_filename(db):
    _insert(content="命中", group_openid="G1", timestamp=100)
    _insert(content="不命中", group_openid="G2", timestamp=200)
    resp = _export(group_openid="G1")
    payload = asyncio.run(_export_body(resp))
    text = payload[3:].decode("utf-8")
    rows = list(csv.reader(io.StringIO(text, newline="")))
    assert len(rows) == 2, "只导出过滤命中的行"
    assert rows[1][8] == "命中"
    assert 'filename="messages_' in resp.headers["content-disposition"]
    assert resp.media_type == "text/csv; charset=utf-8"


def test_csv_export_row_limit_rejected(db, monkeypatch):
    monkeypatch.setattr(routes_messages, "_EXPORT_ROW_LIMIT", 2)
    _insert_n(3)
    with pytest.raises(Exception) as ei:
        _export()
    assert getattr(ei.value, "status_code", None) == 400, "超行数上限应拒绝导出"


# ---------- 查询计数与数据一致性 ----------


def test_search_count_matches_rows(db):
    _seed = [_insert(content=f"m{i}", timestamp=100 + i) for i in range(5)]
    r = _search(page_size=200)
    assert r["total"] == len(_seed)
    assert len(r["items"]) == 5
    # 全库行数与查询总数一致
    with storage_db.get_session() as session:
        assert len(session.exec(select(storage_models.Message)).all()) == 5
