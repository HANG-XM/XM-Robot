"""图文卡片（msg_type=8）构造与本地校验。

官方变更记录 20261028 新增：群聊 / 单聊都能发图文卡片。结构来自两个发送接口的
`MessageCard` schema（2026-10 核对，群聊单聊完全一致）：

    card = {
        "type": "tuwen",
        "content": {"title": ..., "description": ..., "url": ..., "pic_url": ...},
    }

本地只校验官方**明写**的规则，不凭猜测加限制（同 `keyboard.py` 的口径）：

| 规则 | 官方原文 |
|---|---|
| `type` 必须是 `tuwen` | 「卡片类型：tuwen：图文卡片」 |
| `title` 必填，1–50 字符 | 「当 type=tuwen，时必须包括：title(1-50 字符)」 |
| `description` 必填，1–200 字符 | 同上 |
| `url` 必填，**必须 https**，≤1024 字符 | 同上 |
| `pic_url` 必填，**必须 https**，≤1024 字符 | 同上 |

**待真机确认**：`pic_url` 能不能用素材管理的 `qqbot-media://` 引用。官方这里只写
「必须为 https」，没说支持 media 引用，而素材管理文档说 `qqbot-media://` 用于
Markdown 消息。本地先按官方口径只放行 https，等真机验证过再决定要不要放开。
"""

from typing import Any

# 官方：卡片类型只有 tuwen（图文卡片）
CARD_TYPE_TUWEN = "tuwen"

# 官方上限（字符数，不是字节）
MAX_TITLE_LEN = 50
MAX_DESCRIPTION_LEN = 200
MAX_URL_LEN = 1024


def build_card(title: str, description: str, url: str, pic_url: str) -> dict:
    """把四个字段组装成官方 `card` 载荷（含本地校验）。

    Args:
        title: 卡片标题，1–50 字符。
        description: 卡片描述，1–200 字符。
        url: 点击卡片跳转的链接，**必须 https**，≤1024 字符。
        pic_url: 卡片封面图，**必须 https**，≤1024 字符。

    Returns:
        可直接传给 `ctx.reply_card(...)` 的 dict。

    Raises:
        ValueError: 任一字段缺失、超长，或 url / pic_url 不是 https。
    """
    content = {
        "title": _check_text("title", title, MAX_TITLE_LEN),
        "description": _check_text("description", description, MAX_DESCRIPTION_LEN),
        "url": _check_https("url", url),
        "pic_url": _check_https("pic_url", pic_url),
    }
    return {"type": CARD_TYPE_TUWEN, "content": content}


def _check_text(name: str, value: Any, max_len: int) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValueError(f"图文卡片缺少 {name}（官方：type=tuwen 时必填）")
    if len(text) > max_len:
        raise ValueError(
            f"图文卡片 {name} 超长（{len(text)} 字符 > 官方上限 {max_len}）：{text[:20]!r}…"
        )
    return text


def _check_https(name: str, value: Any) -> str:
    text = "" if value is None else str(value).strip()
    if not text:
        raise ValueError(f"图文卡片缺少 {name}（官方：type=tuwen 时必填）")
    if not text.lower().startswith("https://"):
        # 平台要求 https；http 链接或 qqbot-media:// 引用在这里先拦住，省一次必然失败的请求
        raise ValueError(
            f"图文卡片 {name} 必须是 https 链接（官方硬要求），收到：{text[:60]!r}；"
            "本地图片请先上传到公网可访问的 https 图床"
        )
    if len(text) > MAX_URL_LEN:
        raise ValueError(f"图文卡片 {name} 超长（{len(text)} 字符 > 官方上限 {MAX_URL_LEN}）")
    return text
