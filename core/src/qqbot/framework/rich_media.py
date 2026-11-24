"""富媒体服务：上传文件获取 file_info，再以 msg_type=7 被动回复发送。

流程：上传 -> file_info -> 发送（msg_type=7，经 sender 携带 msg_id + msg_seq）。

上传有两条通道，按上传源分流：
- **公网 http(s) URL** → 整文件上传（post_*_file 的 url 参数，平台自己拉取）；
- **本地文件** → 分片上传（upload_prepare -> 分片 PUT -> part_finish -> 合并），
  因为整文件上传只吃 URL，本地文件根本没有直传通道。

单聊/群聊上传接口**互不通用**（端点、预上传、分片确认都要同场景），所以每个
入口都要求调用方先给出 scene。

素材管理（官方变更记录 20261021）：图片直传四步流 —— prepare 申请 ->
COS 预签名 PUT 直传 -> complete 换取 image_id 引用。botpy-v2 1.0.2 尚无
此组接口，走 Route 旁路调用 botpy 自带 _http（鉴权/token 刷新/域名全由
它负责）；唯一例外是 COS PUT 直传，用 httpx 完成（预签名 URL 自带鉴权）。
"""

import asyncio
import hashlib
from pathlib import Path
from typing import Any

import httpx
from botpy.http import Route

from qqbot.framework.errors import QQBotFrameworkError, err_code
from qqbot.logging import get_logger

log = get_logger("rich_media")

# 富媒体硬限制（官方 file_type 表：图片/语音软限 20MB、视频 30MB，硬限一律 200MB；
# 超软限平台会**静默降级成文件卡片**，所以只在硬限这里拦，降级行为不代管）
MEDIA_MAX_SIZE = 200 * 1024 * 1024

# 分片上传：md5_10m 取样长度是官方固定值（文件前 10002432 字节）
MD5_10M_BYTES = 10002432
# prepare 未下发 block_size 时的兜底分片大小（官方默认 5MB）
CHUNK_FALLBACK = 5 * 1024 * 1024
# 单分片 PUT 超时与重试：官方建议上传接口超时 ≥ 5 秒；单片失败重试不放大到整文件
CHUNK_PUT_TIMEOUT = 60.0
CHUNK_RETRIES = 3
CHUNK_RETRY_DELAY = 1.0

# file_type 取值：1 图片 2 视频 3 语音 4 文件
FILE_TYPES = {1: "图片", 2: "视频", 3: "语音", 4: "文件"}

# file_type=1 的合法图片扩展名（平台只认这些，其它格式报 850019 不支持的文件格式）
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}


def _digests(path: Path) -> tuple[str, str, str]:
    """一次遍历算出 (整文件 md5, 整文件 sha1, 前 10002432 字节 md5)。

    不能整读进内存：图片可能几十 MB。md5_10m 在文件不足 10002432 字节时
    等于整文件 md5 —— 官方就是这么定义的，不需要特判。
    """
    full_md5 = hashlib.md5()
    full_sha1 = hashlib.sha1()
    head_md5 = hashlib.md5()
    head_left = MD5_10M_BYTES
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            full_md5.update(chunk)
            full_sha1.update(chunk)
            if head_left > 0:
                take = chunk[:head_left]
                head_md5.update(take)
                head_left -= len(take)
    return full_md5.hexdigest(), full_sha1.hexdigest(), head_md5.hexdigest()


def content_type_for(name: str, file_type: int) -> str:
    """按 file_type 与扩展名给出 media 记录里的 content_type。

    file_type=1 时扩展名必须在平台白名单内 —— 本地先拦，省一次必然失败的
    上传（平台报 850019，措辞是「不支持的文件格式」，用户看不出是扩展名问题）。
    """
    ext = Path(name).suffix.lower().lstrip(".")
    if file_type == 1:
        if ext not in IMAGE_EXTS:
            raise QQBotFrameworkError(
                f"图片类型只支持 {'/'.join(sorted(IMAGE_EXTS))}，当前为 .{ext or '（无扩展名）'}；"
                f"其它格式请按「文件」发送"
            )
        return "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext}"
    return "application/octet-stream"

# ---------- 素材管理 ----------

# 支持的图片扩展名 -> Content-Type（官方口径 png/jpeg/gif/webp，错误码 40035001）
IMAGE_CONTENT_TYPES = {
    "png": "image/png",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
}

# 素材单文件大小上限：10MB（超限报 40035002）
IMAGE_MAX_SIZE = 10 * 1024 * 1024

# COS 直传超时（秒）；10MB 图片在慢网络下的直传上限
COS_PUT_TIMEOUT = 60


def markdown_image(url: str, alt: str = "", width: int | None = None, height: int | None = None) -> str:
    """产出 QQ Markdown 图片语法 `![alt #Wpx #Hpx](url)`，宽高可选。

    纯函数，供插件把 image url 拼进 ctx.reply_markdown。
    """
    dims = ""
    if width:
        dims += f" #{width}px"
    if height:
        dims += f" #{height}px"
    return f"![{alt}{dims}]({url})"


class RichMediaService:
    """富媒体上传与发送。"""

    def __init__(self, api: Any) -> None:
        self.api = api

    def set_api(self, api: Any) -> None:
        """客户端就绪后注入 botpy BotAPI。"""
        self.api = api

    async def upload_and_send(
        self, ctx: Any, file_path: str, file_type: int = 1, *, event: Any = None
    ) -> Any:
        """上传并以 msg_type=7 被动回复发送。

        ctx 为 PluginContext（取事件场景与发送通道）。
        `file_path` 既可以是公网 http(s) URL，也可以是**本地路径**（走分片上传）。
        `event`：显式指定发送用事件，缺省取 ctx.event —— 私聊回复群消息发送者
        （`ctx.reply_private_media`）传「单聊投影事件」：上传端点跨场景不互通，
        必须按单聊端点上传，再以群消息的 msg_id 作凭据发送。
        """
        event = event if event is not None else ctx.event
        scene = "c2c" if event.message_scene == "c2c" else "group"
        target = event.user_openid if scene == "c2c" else event.group_openid

        info = await self.upload_media(scene, target, file_path, file_type)
        log.info(
            "富媒体上传完成：type={}({}) ttl={} file_info={}",
            file_type, FILE_TYPES[file_type], info.get("ttl"),
            str(info["file_info"])[:12] + "…",
        )

        # 被动回复通道发送（自动携带 msg_id + msg_seq）
        return await ctx.framework.sender.reply_media(event, info["file_info"])

    async def upload_media(
        self,
        scene: str,
        target_id: str,
        file_path: str,
        file_type: int = 1,
    ) -> dict:
        """统一上传入口：公网 URL 走整文件上传，本地文件走分片上传。

        返回 `{file_info, filename, size, content_type, ttl}`。
        **scene 决定端点**：单聊与群聊的上传接口互不通用，跨场景用会失败，
        所以调用方必须先确定 scene（主动消息页面由用户选的「单聊/群聊」决定）。
        """
        self._require_api()
        if file_type not in FILE_TYPES:
            raise QQBotFrameworkError(f"未知 file_type：{file_type}（应为 1-4）")
        if scene not in ("c2c", "group"):
            raise QQBotFrameworkError(f"未知 scene：{scene}（应为 c2c / group）")

        value = str(file_path)
        if value.startswith(("http://", "https://")):
            # URL 拉取模式：文件名只能从 URL 末段猜，大小由平台判定，本地拿不到
            name = value.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or "未命名文件"
            media = await self._post_file(scene, target_id, file_type, url=value)
            return {
                "file_info": self._file_info_of(media),
                "filename": name,
                "size": None,
                "content_type": content_type_for(name, file_type),
                "ttl": media.get("ttl") if isinstance(media, dict) else None,
            }

        path = Path(value)
        if not path.is_file():
            raise QQBotFrameworkError(f"文件不存在：{value}")
        return await self._upload_local_chunked(scene, target_id, path, file_type)

    async def _upload_local_chunked(
        self, scene: str, target_id: str, path: Path, file_type: int
    ) -> dict:
        """本地文件分片上传：prepare -> 逐片 PUT + part_finish -> 合并拿 file_info。

        平台整文件上传只吃公网 URL，本地文件没有直传通道，所以必须走这条路。
        分片大小与并发数由 prepare 下发，这里串行上传（concurrency 默认为 1）。
        """
        name = path.name
        size = path.stat().st_size
        if size <= 0:
            raise QQBotFrameworkError(f"文件为空，无法发送：{path}")
        if size > MEDIA_MAX_SIZE:
            raise QQBotFrameworkError(
                f"文件超过平台硬限制 200MB（{size} 字节）：{path}"
            )
        ctype = content_type_for(name, file_type)
        md5, sha1, md5_10m = _digests(path)

        try:
            if scene == "c2c":
                prep = await self.api.post_c2c_upload_prepare(
                    openid=target_id, file_type=file_type, file_size=str(size),
                    file_name=name, md5=md5, sha1=sha1, md5_10m=md5_10m,
                )
            else:
                prep = await self.api.post_group_upload_prepare(
                    group_openid=target_id, file_type=file_type, file_size=str(size),
                    file_name=name, md5=md5, sha1=sha1, md5_10m=md5_10m,
                )
        except RuntimeError as e:
            raise QQBotFrameworkError(f"预上传失败(平台 {err_code(e)})：{name}") from e

        if not isinstance(prep, dict) or not prep.get("upload_id"):
            raise QQBotFrameworkError(f"预上传未返回 upload_id：{prep!r}")
        upload_id = prep["upload_id"]
        parts = prep.get("parts") or []
        if not parts:
            raise QQBotFrameworkError(f"预上传未返回分片列表：{prep!r}")
        fallback = int(prep.get("block_size") or CHUNK_FALLBACK)

        with path.open("rb") as fh:
            for part in parts:
                index = int(part.get("index", 0))
                want = int(part.get("block_size") or fallback)
                data = fh.read(want)
                if not data:
                    raise QQBotFrameworkError(
                        f"分片读取越界：index={index} 期望 {want} 字节，实际 0（文件被改动？）"
                    )
                await self._put_chunk(part.get("presigned_url") or "", data)
                part_md5 = hashlib.md5(data).hexdigest()
                try:
                    if scene == "c2c":
                        await self.api.post_c2c_upload_part_finish(
                            openid=target_id, upload_id=upload_id, part_index=index,
                            block_size=str(len(data)), md5=part_md5,
                        )
                    else:
                        await self.api.post_group_upload_part_finish(
                            group_openid=target_id, upload_id=upload_id, part_index=index,
                            block_size=str(len(data)), md5=part_md5,
                        )
                except RuntimeError as e:
                    raise QQBotFrameworkError(
                        f"分片确认失败(平台 {err_code(e)})：index={index} {name}"
                    ) from e

        media = await self._post_file(scene, target_id, file_type, upload_id=upload_id)
        log.info(
            "分片上传完成：{} scene={} type={} size={} parts={}",
            name, scene, FILE_TYPES[file_type], size, len(parts),
        )
        return {
            "file_info": self._file_info_of(media),
            "filename": name,
            "size": size,
            "content_type": ctype,
            "ttl": media.get("ttl") if isinstance(media, dict) else None,
        }

    async def _post_file(
        self,
        scene: str,
        target_id: str,
        file_type: int,
        *,
        url: str | None = None,
        upload_id: str | None = None,
    ) -> dict:
        """整文件上传 / 分片合并：两处共用，只差 url 与 upload_id 二选一。"""
        try:
            if scene == "c2c":
                return await self.api.post_c2c_file(
                    openid=target_id, file_type=file_type, url=url, upload_id=upload_id,
                )
            return await self.api.post_group_file(
                group_openid=target_id, file_type=file_type, url=url, upload_id=upload_id,
            )
        except RuntimeError as e:
            raise QQBotFrameworkError(f"富媒体上传失败(平台 {err_code(e)})") from e

    @staticmethod
    def _file_info_of(media: Any) -> str:
        file_info = media.get("file_info") if isinstance(media, dict) else None
        if not file_info:
            raise QQBotFrameworkError(f"富媒体上传未返回 file_info：{media!r}")
        return file_info

    async def _put_chunk(self, presigned_url: str, data: bytes) -> None:
        """分片 PUT（不走 botpy，预签名 URL 自带鉴权）。

        失败重试 CHUNK_RETRIES 次：单片网络抖动不该让整个文件重传。
        """
        if not presigned_url:
            raise QQBotFrameworkError("预上传未返回该分片的 presigned_url")
        timeout = httpx.Timeout(CHUNK_PUT_TIMEOUT, connect=10.0)
        last: Exception | None = None
        async with httpx.AsyncClient(timeout=timeout) as client:
            for attempt in range(CHUNK_RETRIES):
                try:
                    resp = await client.put(
                        presigned_url, content=data,
                        headers={"Content-Type": "application/octet-stream"},
                    )
                    if resp.status_code < 300:
                        return
                    last = QQBotFrameworkError(f"分片 PUT 失败：HTTP {resp.status_code}")
                except httpx.HTTPError as e:  # 连接中断/超时
                    last = e
                if attempt < CHUNK_RETRIES - 1:
                    await asyncio.sleep(CHUNK_RETRY_DELAY)
        raise QQBotFrameworkError(f"分片上传失败（重试 {CHUNK_RETRIES} 次）：{last!r}")

    # ---------- 素材管理（图片直传，官方变更记录 20261021）----------

    def _require_api(self) -> None:
        if self.api is None:
            raise QQBotFrameworkError("BotAPI 尚未注入（QQ 客户端未连接），无法使用素材管理")

    async def upload_image(self, file_path: str) -> dict:
        """图片直传：prepare 申请 -> COS PUT 直传 -> complete 换引用。

        返回 `{image_id, url, preview_url}`：
        - url 为 `qqbot-media://image/v1/<token>` 引用（90 天滑动 TTL），可写进
          Markdown 长期引用（配合 markdown_image()）；
        - preview_url 为短时效预览地址，**不得持久化**；
        - upload_id 仅在内部流转，不对外返回。
        """
        self._require_api()

        path = Path(file_path)
        if not path.is_file():
            raise QQBotFrameworkError(f"图片文件不存在：{file_path}")

        content_type = IMAGE_CONTENT_TYPES.get(path.suffix.lstrip(".").lower())
        if content_type is None:
            raise QQBotFrameworkError(
                f"不支持的图片格式：{path.suffix or '（无扩展名）'}"
                "（仅支持 png/jpeg/gif/webp，平台错误码 40035001）"
            )

        data = path.read_bytes()
        if len(data) > IMAGE_MAX_SIZE:
            raise QQBotFrameworkError(
                f"图片超过大小上限：{len(data)} 字节 > 10MB（平台错误码 40035002）"
            )

        file_name = path.name
        md5 = hashlib.md5(data).hexdigest()  # 32 位十六进制
        sha1 = hashlib.sha1(data).hexdigest()  # 40 位十六进制

        # 步骤 1：prepare 申请上传任务
        route = Route("POST", "/v2/media-images/prepare")
        try:
            prep = await self.api._http.request(
                route,
                json={
                    "file_name": file_name,
                    "file_size": len(data),
                    "content_type": content_type,
                    "md5": md5,
                    "sha1": sha1,
                },
            )
        except RuntimeError as e:
            raise QQBotFrameworkError(
                f"图片上传 prepare 失败(平台 {err_code(e)})：{file_name}"
            ) from e
        upload_id = prep.get("upload_id") if isinstance(prep, dict) else None
        presigned_url = prep.get("presigned_url") if isinstance(prep, dict) else None
        if not upload_id or not presigned_url:
            raise QQBotFrameworkError(f"图片上传 prepare 未返回 upload_id/presigned_url：{prep!r}")

        # 步骤 2：COS 预签名 PUT 直传（不走 botpy），ETag 去引号即文件 MD5
        etag = (await self._cos_put(presigned_url, data, content_type)).strip('"')

        # 步骤 3：complete 换取引用（ETag 去引号即文件 MD5；不一致平台报 40035003）
        route = Route("POST", "/v2/media-images/complete")
        try:
            done = await self.api._http.request(
                route, json={"upload_id": upload_id, "md5": etag}
            )
        except RuntimeError as e:
            raise QQBotFrameworkError(
                f"图片上传 complete 失败(平台 {err_code(e)})：{file_name}"
            ) from e
        image_id = done.get("image_id") if isinstance(done, dict) else None
        url = done.get("url") if isinstance(done, dict) else None
        if not image_id or not url:
            raise QQBotFrameworkError(f"图片上传 complete 未返回 image_id/url：{done!r}")

        log.info(
            "图片直传完成：{} image_id={} ttl={}（preview_url 为短时效，不持久化）",
            file_name, image_id, done.get("ttl"),
        )
        return {"image_id": image_id, "url": url, "preview_url": done.get("preview_url")}

    async def _cos_put(self, presigned_url: str, data: bytes, content_type: str) -> str:
        """COS 预签名直传（唯一不走 botpy 的请求），返回原始 ETag（调用方负责去引号）。

        Content-Type 必须与 prepare 声明逐字节一致，否则 COS 返回 403。
        """
        timeout = httpx.Timeout(COS_PUT_TIMEOUT, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.put(
                presigned_url, content=data, headers={"Content-Type": content_type}
            )
        if resp.status_code >= 300:
            raise QQBotFrameworkError(
                f"COS 直传失败：HTTP {resp.status_code}（确认 Content-Type 与 prepare 声明一致）"
            )
        return resp.headers.get("ETag") or ""

    async def list_images(self, cursor: str = "") -> dict:
        """素材列表（游标分页），响应原样透传：images[] + next_cursor（空=末页）+ total。"""
        self._require_api()
        route = Route("GET", "/v2/media-images")
        params = {"cursor": cursor} if cursor else None
        try:
            resp = await self.api._http.request(route, params=params)
        except RuntimeError as e:
            raise QQBotFrameworkError(f"素材列表查询失败(平台 {err_code(e)})") from e
        total = resp.get("total") if isinstance(resp, dict) else None
        log.info("素材列表查询：total={} cursor={}", total, cursor or "（首页）")
        return resp

    async def delete_image(self, image_id: str) -> None:
        """删除素材释放配额（不存在报 40035008，原样透传）。"""
        self._require_api()
        route = Route("DELETE", "/v2/media-images/{image_id}/delete", image_id=image_id)
        try:
            await self.api._http.request(route)
        except RuntimeError as e:
            raise QQBotFrameworkError(
                f"素材删除失败(平台 {err_code(e)})：image_id={image_id}"
            ) from e
        log.info("素材已删除：image_id={}", image_id)
