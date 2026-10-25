"""富媒体服务：上传文件获取 file_info，再以 msg_type=7 被动回复发送。

流程：上传（post_*_file）-> file_info -> 发送（msg_type=7，经 sender 携带
msg_id + msg_seq）。单聊/群聊上传接口不互通，按事件场景选择端点。

注意：botpy 的整文件上传接口（post_*_file）以 URL 拉取模式工作，平台仅接受
可公网访问的 http(s) 资源地址；本地文件直传需走分片上传通道（本阶段 TODO）。

素材管理（官方变更记录 20261021）：图片直传四步流 —— prepare 申请 ->
COS 预签名 PUT 直传 -> complete 换取 image_id 引用。botpy-v2 1.0.2 尚无
此组接口，走 Route 旁路调用 botpy 自带 _http（鉴权/token 刷新/域名全由
它负责）；唯一例外是 COS PUT 直传，用 httpx 完成（预签名 URL 自带鉴权）。
"""

import hashlib
from pathlib import Path
from typing import Any

import httpx
from botpy.http import Route

from qqbot.framework.errors import QQBotFrameworkError, err_code
from qqbot.logging import get_logger

log = get_logger("rich_media")

# 整文件上传大小上限（10MB），超出走分片（TODO）
MAX_WHOLE_FILE_SIZE = 10 * 1024 * 1024

# file_type 取值：1 图片 2 视频 3 语音 4 文件
FILE_TYPES = {1: "图片", 2: "视频", 3: "语音", 4: "文件"}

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

    async def upload_and_send(self, ctx: Any, file_path: str, file_type: int = 1) -> Any:
        """上传并以 msg_type=7 被动回复发送。

        ctx 为 PluginContext（取事件场景与发送通道）。
        """
        if self.api is None:
            raise RuntimeError("BotAPI 尚未注入，无法上传富媒体")
        if file_type not in FILE_TYPES:
            raise QQBotFrameworkError(f"未知 file_type：{file_type}（应为 1-4）")

        url = self._resolve_url(file_path)
        event = ctx.event

        if event.message_scene == "c2c":
            media = await self.api.post_c2c_file(
                openid=event.user_openid, file_type=file_type, url=url,
            )
        else:
            media = await self.api.post_group_file(
                group_openid=event.group_openid, file_type=file_type, url=url,
            )

        file_info = media.get("file_info") if isinstance(media, dict) else None
        if not file_info:
            raise QQBotFrameworkError(f"富媒体上传未返回 file_info：{media!r}")
        log.info("富媒体上传完成：type={}({}) ttl={}", file_type, FILE_TYPES[file_type], media.get("ttl"))

        # 被动回复通道发送（自动携带 msg_id + msg_seq）
        return await ctx.framework.sender.reply_media(event, file_info)

    def _resolve_url(self, file_path: str) -> str:
        """解析上传源：http(s) URL 直接使用；本地小文件本阶段不支持直传。"""
        value = str(file_path)
        if value.startswith(("http://", "https://")):
            return value

        path = Path(value)
        if not path.is_file():
            raise QQBotFrameworkError(f"文件不存在：{value}")
        size = path.stat().st_size
        if size > MAX_WHOLE_FILE_SIZE:
            # TODO: 分片上传（upload_prepare -> 分片 PUT -> upload_part_finish -> post_*_file）
            raise QQBotFrameworkError(
                f"文件超过 10MB（{size} 字节），分片上传尚未实现（TODO）：{value}"
            )
        # 平台整文件上传为 URL 拉取模式，无本地二进制通道
        raise QQBotFrameworkError(
            "平台整文件上传仅接受可公网访问的 http(s) URL；"
            "本地文件直传待分片上传阶段实现（TODO）：" + value
        )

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
