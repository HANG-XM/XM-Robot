"""RichMediaService 素材管理（图片直传）单元测试。

覆盖：四步直传流的 Route 路径与载荷 / COS PUT 的 URL-二进制体-Content-Type /
ETag 去引号 / md5 不符(40035003) / 超 10MB(40035002) / 格式不支持(40035001) /
配额超限(40035007) 透传 / 列表与删除的分页参数 / markdown_image 纯函数。
全部用 FakeHttp 记录调用，不触网。异步断言用 asyncio.run（与既有测试同范式）。
"""

import asyncio
import hashlib

import pytest
from botpy.errors import ApiError

from qqbot.framework.errors import QQBotFrameworkError
from qqbot.framework.rich_media import RichMediaService, markdown_image


# ---------- 夹具 ----------

class FakeHttp:
    """记录调用的假 botpy HTTP 层。results 依次出队，异常元素会被抛出。"""

    def __init__(self, results=None):
        self.calls: list[tuple[object, dict]] = []
        self._results = list(results or [])

    async def request(self, route, **kw):
        self.calls.append((route, kw))
        if not self._results:
            return {}
        item = self._results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeApi:
    def __init__(self, http):
        self._http = http


def make_service(results=None) -> tuple[RichMediaService, FakeHttp]:
    http = FakeHttp(results)
    return RichMediaService(api=FakeApi(http)), http


PNG_BYTES = b"\x89PNG\r\n\x1a\n fake image payload"
PNG_MD5 = hashlib.md5(PNG_BYTES).hexdigest()
PNG_SHA1 = hashlib.sha1(PNG_BYTES).hexdigest()


@pytest.fixture()
def png_file(tmp_path):
    p = tmp_path / "cat.png"
    p.write_bytes(PNG_BYTES)
    return str(p)


def patch_cos_put(monkeypatch, svc, etag='"d41d8cd98f00b204e9800998ecf8427e"'):
    """替换 COS 直传为记录式假实现，返回调用记录列表。"""
    calls: list[tuple[str, bytes, str]] = []

    async def fake_put(url, data, content_type):
        calls.append((url, data, content_type))
        return etag

    monkeypatch.setattr(svc, "_cos_put", fake_put)
    return calls


# ---------- upload_image：四步直传流 ----------

def test_upload_image_happy_path(monkeypatch, png_file):
    svc, http = make_service(
        results=[
            {"upload_id": "UP1", "presigned_url": "https://cos.example.com/u1", "expires_in": 14400},
            {"image_id": "IMG1", "url": "qqbot-media://image/v1/tok", "ttl": 90 * 86400,
             "preview_url": "https://preview.example.com/short"},
        ]
    )
    cos_calls = patch_cos_put(monkeypatch, svc)

    result = asyncio.run(svc.upload_image(png_file))

    # 步骤 1：prepare —— 路径与载荷
    route, kw = http.calls[0]
    assert route.method == "POST"
    assert route.path == "/v2/media-images/prepare"
    assert kw["json"] == {
        "file_name": "cat.png",
        "file_size": len(PNG_BYTES),
        "content_type": "image/png",
        "md5": PNG_MD5,
        "sha1": PNG_SHA1,
    }

    # 步骤 2：COS PUT —— URL / 二进制体 / Content-Type 逐字节一致
    assert len(cos_calls) == 1
    cos_url, cos_data, cos_type = cos_calls[0]
    assert cos_url == "https://cos.example.com/u1"
    assert cos_data == PNG_BYTES
    assert cos_type == "image/png"

    # 步骤 3：complete —— upload_id + ETag 去引号后的 md5
    route2, kw2 = http.calls[1]
    assert route2.method == "POST"
    assert route2.path == "/v2/media-images/complete"
    assert kw2["json"] == {"upload_id": "UP1", "md5": "d41d8cd98f00b204e9800998ecf8427e"}

    # 返回值：只暴露 image_id / url / preview_url，upload_id 不外泄
    assert result == {
        "image_id": "IMG1",
        "url": "qqbot-media://image/v1/tok",
        "preview_url": "https://preview.example.com/short",
    }
    assert "upload_id" not in result


def test_upload_image_etag_quotes_stripped(monkeypatch, png_file):
    """ETag 带引号时必须去掉引号再作为 md5 提交 complete。"""
    svc, http = make_service(
        results=[
            {"upload_id": "UP1", "presigned_url": "https://cos/u1"},
            {"image_id": "IMG1", "url": "u", "preview_url": "p"},
        ]
    )
    patch_cos_put(monkeypatch, svc, etag='"abc-def"')
    asyncio.run(svc.upload_image(png_file))
    assert http.calls[1][1]["json"]["md5"] == "abc-def"


def test_upload_image_md5_mismatch_wrapped(monkeypatch, png_file):
    """complete 阶段 md5 不一致：平台 40035003 原文保留。"""
    svc, _ = make_service(
        results=[
            {"upload_id": "UP1", "presigned_url": "https://cos/u1"},
            ApiError("上传任务无效", 40035003),
        ]
    )
    patch_cos_put(monkeypatch, svc, etag='"deadbeef"')
    with pytest.raises(QQBotFrameworkError, match="40035003"):
        asyncio.run(svc.upload_image(png_file))


def test_upload_image_quota_40035007_passthrough(png_file):
    """素材数量超限（40035007）从 prepare 阶段原样透传。"""
    svc, _ = make_service(results=[ApiError("超出数量限制", 40035007)])
    with pytest.raises(QQBotFrameworkError, match="40035007"):
        asyncio.run(svc.upload_image(png_file))


def test_upload_image_over_10mb(tmp_path):
    p = tmp_path / "big.png"
    p.write_bytes(b"\x00" * (10 * 1024 * 1024 + 1))
    svc, http = make_service()
    with pytest.raises(QQBotFrameworkError, match="40035002"):
        asyncio.run(svc.upload_image(str(p)))
    assert http.calls == []  # 本地拦截，不发请求


def test_upload_image_bad_extension(tmp_path):
    p = tmp_path / "note.txt"
    p.write_bytes(b"x")
    svc, http = make_service()
    with pytest.raises(QQBotFrameworkError, match="40035001"):
        asyncio.run(svc.upload_image(str(p)))
    assert http.calls == []


def test_upload_image_file_not_found():
    svc, http = make_service()
    with pytest.raises(QQBotFrameworkError, match="不存在"):
        asyncio.run(svc.upload_image("Z:/no/such/cat.png"))
    assert http.calls == []


def test_upload_image_without_api(png_file):
    svc = RichMediaService(api=None)
    with pytest.raises(QQBotFrameworkError, match="BotAPI"):
        asyncio.run(svc.upload_image(png_file))


# ---------- COS 直传超时 ----------

def test_cos_put_passes_timeout(monkeypatch):
    """AsyncClient 必须显式设置超时：httpx 默认 5 秒会误杀慢网大图。"""
    import qqbot.framework.rich_media as rich_media

    captured: dict = {}

    class FakeAsyncClient:
        def __init__(self, timeout=None):
            captured["timeout"] = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def put(self, url, content=None, headers=None):
            class Resp:
                status_code = 200
                headers = {"ETag": '"ok"'}

            return Resp()

    monkeypatch.setattr(rich_media.httpx, "AsyncClient", FakeAsyncClient)
    svc, _ = make_service()
    etag = asyncio.run(svc._cos_put("https://cos/u1", b"data", "image/png"))
    assert etag == '"ok"'
    assert captured["timeout"] is not None


# ---------- list_images / delete_image ----------

def test_list_images_passthrough_with_cursor():
    svc, http = make_service(results=[{"images": [{"image_id": "A"}], "next_cursor": "", "total": 1}])
    resp = asyncio.run(svc.list_images("CUR"))
    route, kw = http.calls[0]
    assert route.method == "GET"
    assert route.path == "/v2/media-images"
    assert kw["params"] == {"cursor": "CUR"}
    assert resp["total"] == 1


def test_list_images_first_page_no_cursor_param():
    """首页不带 cursor 查询参数。"""
    svc, http = make_service(results=[{"images": [], "next_cursor": "", "total": 0}])
    asyncio.run(svc.list_images())
    _, kw = http.calls[0]
    assert kw["params"] is None


def test_delete_image_route():
    svc, http = make_service(results=[{}])
    asyncio.run(svc.delete_image("IMG9"))
    route, _ = http.calls[0]
    assert route.method == "DELETE"
    assert route.path == "/v2/media-images/{image_id}/delete"
    assert route.parameters == {"image_id": "IMG9"}
    # 路径参数确实被格式化进 URL
    assert "IMG9" in route.url


def test_delete_image_not_found_40035008():
    svc, _ = make_service(results=[ApiError("素材不存在", 40035008)])
    with pytest.raises(QQBotFrameworkError, match="40035008"):
        asyncio.run(svc.delete_image("NOPE"))


# ---------- markdown_image 纯函数 ----------

def test_markdown_image_plain():
    assert markdown_image("u", alt="u") == "![u](u)"
    assert markdown_image("u") == "![](u)"


def test_markdown_image_with_dims():
    assert markdown_image("u", alt="图", width=540, height=360) == "![图 #540px #360px](u)"
    assert markdown_image("u", width=100) == "![ #100px](u)"


def test_markdown_image_url_passthrough():
    """url 含特殊字符时原样嵌入，不做转义（转义是插件层的事）。"""
    url = "qqbot-media://image/v1/a b"
    assert markdown_image(url, alt="x") == f"![x]({url})"
