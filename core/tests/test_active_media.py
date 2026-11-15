"""主动消息发送图片/文件：分片上传 + 转发 media + 出站附件记账。

这条链有四段，少一段就是死代码：
1. **上传**：本地文件没有直传通道（整文件上传只吃公网 URL），必须
   upload_prepare -> 逐片 PUT -> part_finish -> 合并拿 file_info；
2. **端点隔离**：单聊与群聊的上传接口互不通用，scene 传错必然失败；
3. **发送**：msg_type=7 + media={"file_info": ...}；
4. **记账**：消息流里那条 out 记录要带 media（content_type + filename），
   否则又是一个空气泡 —— 和 0.3.22 修入站附件前的症状一模一样。

出站附件刻意**不带 url**：平台返回的 file_info 是内部引用，不是可访问地址，
前端据此渲染「已发送 · 无预览」占位，而不是「图片加载失败」。
"""

import asyncio
import hashlib
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlmodel import select

from qqbot.api.routes_plugins import ActiveSendBody, active_send
from qqbot.framework import rich_media as rm_mod
from qqbot.framework.active_service import ActiveMessageService
from qqbot.framework.normalizer import load_media
from qqbot.framework.rich_media import RichMediaService, content_type_for
from qqbot.storage import db as storage_db
from qqbot.storage import models


@pytest.fixture
def probe_db(tmp_path):
    storage_db.init_db(tmp_path / "probe.db")


class FakeApi:
    """假 BotAPI：记录每次调用，按需返回预上传/合并/发送结果。"""

    def __init__(self, body: bytes = b"0123456789", parts=None):
        payload_hash = hashlib.md5(body).hexdigest()
        self.calls: list[tuple[str, str, dict]] = []
        # 默认两片：4 字节 + 6 字节，正好覆盖 10 字节
        self.prep = {
            "upload_id": "UP-1",
            "block_size": "4",
            "parts": parts
            if parts is not None
            else [
                {"index": 0, "presigned_url": "https://cos.example/0", "block_size": "4"},
                {"index": 1, "presigned_url": "https://cos.example/1", "block_size": "6"},
            ],
            "upload_config": {"concurrency": 1, "retry_timeout": 300, "retry_delay": 1},
        }
        self.payload_hash = payload_hash

    async def post_group_upload_prepare(self, **kw):
        self.calls.append(("prepare", "group", kw))
        return self.prep

    async def post_c2c_upload_prepare(self, **kw):
        self.calls.append(("prepare", "c2c", kw))
        return self.prep

    async def post_group_upload_part_finish(self, **kw):
        self.calls.append(("part_finish", "group", kw))
        return "ok"

    async def post_c2c_upload_part_finish(self, **kw):
        self.calls.append(("part_finish", "c2c", kw))
        return "ok"

    async def post_group_file(self, **kw):
        self.calls.append(("file", "group", kw))
        return {"file_info": "FI-ABC", "ttl": 3600}

    async def post_c2c_file(self, **kw):
        self.calls.append(("file", "c2c", kw))
        return {"file_info": "FI-ABC", "ttl": 3600}

    async def post_group_message(self, **kw):
        self.calls.append(("send", "group", kw))
        return {"id": "M-OK"}

    async def post_c2c_message(self, **kw):
        self.calls.append(("send", "c2c", kw))
        return {"id": "M-OK"}

    def only(self, kind):
        return [c for c in self.calls if c[0] == kind]


class FakeBus:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    async def publish(self, topic, payload):
        self.events.append((topic, payload))


def _service(api, bus=None):
    svc = ActiveMessageService(api=api, storage=storage_db)
    svc._relation_interval = 0.0
    svc.set_bus(bus)
    return svc


def _patch_put(monkeypatch):
    """拦掉真实 HTTP PUT：记录每片字节，断言不靠网络。"""
    sent: list[bytes] = []

    async def fake_put(self, presigned_url, data):
        sent.append(data)

    monkeypatch.setattr(RichMediaService, "_put_chunk", fake_put)
    return sent


# ---------- 上传：分片流程 ----------


def test_upload_local_runs_full_chunked_flow(probe_db, tmp_path, monkeypatch):
    body = b"0123456789"
    f = tmp_path / "photo.png"
    f.write_bytes(body)
    api = FakeApi(body)
    put = _patch_put(monkeypatch)
    rm = RichMediaService(api)

    info = asyncio.run(rm.upload_media("group", "G1", str(f), 1))

    assert info["file_info"] == "FI-ABC"
    assert info["filename"] == "photo.png"
    assert info["size"] == 10
    assert info["content_type"] == "image/png"

    prep = api.only("prepare")[0][2]
    assert prep["file_size"] == "10", "官方要求 file_size 是字符串"
    assert prep["file_name"] == "photo.png"
    assert prep["md5"] == hashlib.md5(body).hexdigest()
    assert prep["sha1"] == hashlib.sha1(body).hexdigest()
    assert prep["md5_10m"] == hashlib.md5(body).hexdigest(), "文件不足 10MB 时 md5_10m 等于整文件"

    assert put == [b"0123", b"456789"], "必须按 prepare 下发的 block_size 逐片读取"

    finishes = api.only("part_finish")
    assert [(c[2]["part_index"], c[2]["block_size"]) for c in finishes] == [(0, "4"), (1, "6")]
    assert finishes[0][2]["md5"] == hashlib.md5(b"0123").hexdigest()
    assert finishes[1][2]["md5"] == hashlib.md5(b"456789").hexdigest()

    final = api.only("file")[0][2]
    assert final["upload_id"] == "UP-1", "合并必须带 upload_id"
    assert final.get("url") is None, "分片合并不能再传 url"


def test_upload_local_uses_scene_specific_endpoints(probe_db, tmp_path, monkeypatch):
    f = tmp_path / "a.png"
    f.write_bytes(b"xx")
    api = FakeApi(b"xx", parts=[{"index": 0, "presigned_url": "u", "block_size": "2"}])
    _patch_put(monkeypatch)
    rm = RichMediaService(api)

    asyncio.run(rm.upload_media("c2c", "U1", str(f), 1))

    scenes = {c[1] for c in api.calls if c[0] in ("prepare", "part_finish", "file")}
    assert scenes == {"c2c"}, f"单聊场景不该碰群聊端点：{api.calls}"
    # 单聊分支的 prepare 参数也要逐项验：只测「调了哪个端点」会漏掉这一支的参数错误
    prep = api.only("prepare")[0][2]
    assert prep["file_size"] == "2", "单聊分支同样要求 file_size 是字符串"
    assert prep["file_name"] == "a.png"
    assert prep["md5"] == hashlib.md5(b"xx").hexdigest()


def test_part_finish_reports_actual_bytes_not_declared_size(probe_db, tmp_path, monkeypatch):
    """part_finish 的 block_size 必须上报**实际**读到的字节数。

    prepare 下发的分片大小是「上限」，最后一片可能只读到一部分；报声明值会让
    服务端合并时按错误长度拼接，文件直接损坏（而且上传阶段不会报错）。
    """
    body = b"0123456789"  # 10 字节
    f = tmp_path / "tail.png"
    f.write_bytes(body)
    api = FakeApi(body, parts=[
        {"index": 0, "presigned_url": "u0", "block_size": "8"},
        {"index": 1, "presigned_url": "u1", "block_size": "8"},  # 声明 8，实际只剩 2
    ])
    put = _patch_put(monkeypatch)
    rm = RichMediaService(api)

    asyncio.run(rm.upload_media("group", "G1", str(f), 1))

    assert put == [b"01234567", b"89"]
    finishes = api.only("part_finish")
    assert [c[2]["block_size"] for c in finishes] == ["8", "2"], \
        f"最后一片必须报实际字节数：{[c[2] for c in finishes]}"


def test_upload_url_branch_skips_prepare(probe_db):
    api = FakeApi()
    rm = RichMediaService(api)

    info = asyncio.run(rm.upload_media("group", "G1", "https://cdn.example/x.jpg", 1))

    assert api.only("prepare") == [], "公网 URL 走整文件上传，不该预上传"
    assert api.only("file")[0][2]["url"] == "https://cdn.example/x.jpg"
    assert info["filename"] == "x.jpg"
    assert info["size"] is None, "URL 拉取模式本地拿不到大小"


def test_md5_10m_only_covers_first_10mb(tmp_path, monkeypatch):
    """md5_10m 取样必须**截断**：整文件 md5 混进去是最容易写错的一处。"""
    data = b"A" * 6 + b"B" * 6
    f = tmp_path / "big.bin"
    f.write_bytes(data)
    monkeypatch.setattr(rm_mod, "MD5_10M_BYTES", 6)

    md5, sha1, md5_10m = rm_mod._digests(f)

    assert md5 == hashlib.md5(data).hexdigest()
    assert sha1 == hashlib.sha1(data).hexdigest()
    assert md5_10m == hashlib.md5(b"A" * 6).hexdigest()
    assert md5_10m != md5, "取样长度生效时结果不可能等于整文件"


def test_image_type_rejects_unknown_extension_but_file_type_accepts(tmp_path):
    with pytest.raises(Exception) as ei:
        content_type_for("x.tiff", 1)
    assert "文件" in str(ei.value), "报错要告诉用户可以按文件发送"
    assert content_type_for("x.tiff", 4) == "application/octet-stream"


# ---------- 发送与记账 ----------


def test_send_group_carries_media_and_records_attachment(probe_db):
    api = FakeApi()
    bus = FakeBus()
    svc = _service(api, bus)

    asyncio.run(svc.send_group(
        "G1", "", msg_type=7,
        media={"file_info": "FI-ABC"},
        media_meta={"content_type": "image/png", "filename": "photo.png", "size": 10},
    ))

    sent = api.only("send")[0][2]
    assert sent["msg_type"] == 7
    assert sent["media"] == {"file_info": "FI-ABC"}

    with storage_db.get_session() as s:
        row = s.exec(select(models.Message)).one()
    media = load_media(row.media)
    assert media and media[0]["filename"] == "photo.png"
    assert media[0]["content_type"] == "image/png"
    assert "url" not in media[0], "出站附件不带 url（file_info 不是可访问地址）"

    payload = [e for e in bus.events if e[0] == "message.sent"][0][1]
    assert payload["media"] and payload["media"][0]["filename"] == "photo.png", \
        "广播也要带 media，否则实时气泡是空白"


def test_send_c2c_carries_media_too(probe_db):
    """单聊分支单独钉一遍：两个出口各写各的，只测群聊会漏掉 c2c 那行。"""
    api = FakeApi()
    svc = _service(api)

    asyncio.run(svc.send_c2c(
        "U1", "", msg_type=7,
        media={"file_info": "FI-ABC"},
        media_meta={"content_type": "application/octet-stream", "filename": "a.zip"},
    ))

    sent = api.only("send")[0][2]
    assert sent["msg_type"] == 7
    assert sent["media"] == {"file_info": "FI-ABC"}, "单聊发送同样要带 media"


def test_text_only_send_still_writes_null_media(probe_db):
    """纯文本路径 media 必须是 None —— 写库字段集合要和表列完全相等。"""
    api = FakeApi()
    svc = _service(api)

    asyncio.run(svc.send_group("G1", "hi"))

    with storage_db.get_session() as s:
        row = s.exec(select(models.Message)).one()
    assert row.media is None
    assert api.only("send")[0][2]["media"] is None


# ---------- 接口层 ----------


class _Req:
    def __init__(self, svc, rm):
        self.app = SimpleNamespace(state=SimpleNamespace(active_service=svc, rich_media=rm))


def test_api_uploads_then_sends_media(probe_db, tmp_path, monkeypatch):
    body = b"0123456789"
    f = tmp_path / "pic.png"
    f.write_bytes(body)
    api = FakeApi(body)
    _patch_put(monkeypatch)
    rm = RichMediaService(api)
    svc = _service(api)

    out = asyncio.run(active_send(
        ActiveSendBody(target_id="G1", content="", is_group=True, file_path=str(f)),
        _Req(svc, rm),
    ))

    assert out["ok"] is True
    sent = api.only("send")[0][2]
    assert sent["msg_type"] == 7 and sent["media"] == {"file_info": "FI-ABC"}
    assert api.only("prepare")[0][1] == "group", "群聊必须用群聊上传端点"


def test_api_rejects_when_no_content_and_no_file(probe_db):
    api = FakeApi()
    svc = _service(api)

    with pytest.raises(HTTPException) as ei:
        asyncio.run(active_send(
            ActiveSendBody(target_id="G1", content="  ", is_group=True),
            _Req(svc, RichMediaService(api)),
        ))
    assert ei.value.status_code == 400


def test_api_guesses_file_type_from_extension(probe_db, tmp_path, monkeypatch):
    """不认识的扩展名当文件发（不该报错），能发的就别拦。"""
    f = tmp_path / "notes.tiff"
    f.write_bytes(b"xx")
    api = FakeApi(b"xx", parts=[{"index": 0, "presigned_url": "u", "block_size": "2"}])
    _patch_put(monkeypatch)
    rm = RichMediaService(api)
    svc = _service(api)

    asyncio.run(active_send(
        ActiveSendBody(target_id="U1", is_group=False, file_path=str(f)),
        _Req(svc, rm),
    ))

    assert api.only("prepare")[0][2]["file_type"] == 4


def test_api_explicit_image_type_on_unknown_ext_returns_400(probe_db, tmp_path):
    f = tmp_path / "x.tiff"
    f.write_bytes(b"xx")
    api = FakeApi(b"xx")
    svc = _service(api)

    with pytest.raises(HTTPException) as ei:
        asyncio.run(active_send(
            ActiveSendBody(target_id="G1", is_group=True, file_path=str(f), file_type=1),
            _Req(svc, RichMediaService(api)),
        ))
    assert ei.value.status_code == 400
    assert api.only("prepare") == [], "本地校验失败不该发出上传请求"
