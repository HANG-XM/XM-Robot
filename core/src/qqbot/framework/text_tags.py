"""Markdown / 文本消息里的内嵌标签构造（官方「文本交互」页，2026-10-26 核对）。

官方把 @ 能力收敛成两个新标签，旧写法 `<@userid>` 与 `@everyone` **即将弃用**：

| 能力 | 标签 | 群聊生效条件 |
|---|---|---|
| @用户 | `<qqbot-at-user id="..." />` | **仅 markdown 消息**；`id` 填 `member_openid`（频道填 `user_openid`） |
| @全部成员 | `<qqbot-at-everyone />` | 文本消息与 markdown 消息都支持；机器人须为**该群管理员**，且**每个群每天仅 1 次**（自然日） |

另有「文字链」（指令标签，2026-10 收录，**仅 markdown 消息**）：

| 能力 | 标签 | 群聊 |
|---|---|---|
| 参数指令 | `<qqbot-cmd-input text="..." show="..." reference="false" />` | **可用**：点击后把文本填进输入框，用户自己回车 |
| 回车指令 | `<qqbot-cmd-enter text="..." />` | **不可用**：只有单聊（C2C）生效，群聊与频道都会退化成输入框指令 |

框架只提供 `cmd_input()`：`cmd_enter` **刻意不做成 helper** —— 它在群里点了没反应、
平台不报错、客户端也不提示，做成随手可调的 API 一定有人在群里用，然后查不出原因。
真需要单聊直接发送，按官方格式手拼 `<qqbot-cmd-enter text="…" />` 并自行 urlencode。

四个最容易踩的坑（写在这里而不是只写文档，因为踩了不会有任何报错）：

1. `at_user()` 塞进 `ctx.reply()`（文本消息）里**不生效** —— 客户端会把这个标签当纯
   文本原样显示出来。群聊里 @ 用户只有 markdown 消息支持，必须走 `ctx.reply_markdown()`。
2. `AT_EVERYONE` 的次数限制是**平台按群按自然日**记的，框架不代管也不记忆；不满足
   「机器人是群管理员」时平台直接拒绝，不满足配额时同样拒绝，都只能由插件自己承担。
3. 三个标签（含 `cmd_input()`）**都只对 markdown 消息生效** —— 放进 `ctx.reply()`
   会被当普通文字原样显示。
4. `cmd_input()` 的 `text`/`show` 需要 urlencode，这里由框架做；**不要自己再编一次**
   （二次编码会变成 `%25E8%25B4%25AD`，用户看到乱码）。
"""

from urllib.parse import quote

# 破坏标签边界的字符：出现在 openid 里会截断属性值或提前闭合标签
_FORBIDDEN_CHARS = ('"', "<", ">")

# 官方：文字链的 text / show「最大限制 100 字符」（按 urlencode 前的原文计）
MAX_CMD_LEN = 100


def at_user(openid: str) -> str:
    """构造「@某个群成员」标签，用于**markdown 消息内容**。

    Args:
        openid: 群聊填被 @ 成员的 `member_openid`；文字子频道填 `user_openid`。
            可直接用 `ctx.event.mentions` 里的值（框架已把 @ 段从正文剥掉，
            只保留 openid 列表）。

    Returns:
        形如 `<qqbot-at-user id="ABCDEF..." />` 的字符串，拼进 markdown 正文即可。

    Raises:
        ValueError: openid 为空，或含有 `"` / `<` / `>` 这类会破坏标签的字符。

    Example:
        >>> await ctx.reply_markdown(f"{at_user(target)} 你的签到已完成 ✅")
    """
    oid = (openid or "").strip()
    if not oid:
        raise ValueError(
            "at_user 需要 member_openid（群聊）或 user_openid（频道），收到空值；"
            "openid 从 ctx.event.mentions 取，不要用 QQ 号"
        )
    bad = [ch for ch in _FORBIDDEN_CHARS if ch in oid]
    if bad:
        raise ValueError(
            f"openid 含非法字符 {' '.join(repr(ch) for ch in bad)}，会破坏标签边界：{oid!r}"
        )
    return f'<qqbot-at-user id="{oid}" />'


# @全部成员标签。**只在群聊**有意义，且受「机器人是群管理员 + 每群每天 1 次」限制。
# 做成常量而不是函数：它没有任何参数，包一层函数只会让人以为是可自由调用的能力。
AT_EVERYONE = "<qqbot-at-everyone />"


def cmd_input(text: str, show: str | None = None, reference: bool = False) -> str:
    """构造「参数指令」文字链，用于 **markdown 消息内容**（群聊可用）。

    客户端渲染成一个可点的标签：点一下把 `text` 填进输入框，用户自己确认后回车。
    适合把长参数指令做成可点项（`购买 10 灵草`、`市场 挂单 灵草 100`），少打错。

    Args:
        text: 点击后填进输入框的文本，1–100 字符。**不要再自己 urlencode**。
        show: 消息里显示给用户看的文字，1–100 字符；不传（或传空白）则平台取 `text`。
            想显示「买 10 个」这类短文案而填 `购买 10 灵草` 时用这个。
        reference: 插入输入框时是否带原文引用回复。仅在 `True` 时输出该属性，
            `False` 走平台默认（不带引用）。

    Returns:
        形如 `<qqbot-cmd-input text="%E8%B4%AD%E4%B9%B0%2010" show="..." />` 的字符串。

    Raises:
        ValueError: `text` 为空或超过 100 字符；`show` 非空时超过 100 字符。

    两个实现选择（踩了就查不出来，所以写在这里）：

    - **用 `quote(..., safe="/")` 而不是 `quote_plus`**：`quote_plus` 把空格编成 `+`，
      而 `+` → 空格只在 form-urlencoded 语义下成立；客户端按 URL 解码时会把 `+` 原样
      显示出来，用户看到 `购买+10+灵草`。`%20` 在任何解码器下都是空格。
    - **不需要像 `at_user()` 那样检查引号/尖括号**：`quote` 已把 `"` `<` `>` 编成
      `%22%3C%3E`，拼进属性不可能截断标签；`&` 也被编成 `%26`，不会把属性值截成两段。

    Example:
        >>> md = "🌿 灵草　¥120\\n" + cmd_input("购买 10 灵草", show="买 10 个")
        >>> await ctx.reply_markdown(md)
    """
    attr = _encode_cmd_attr("text", text, required=True)
    parts = [f'text="{attr}"']
    shown = _encode_cmd_attr("show", show, required=False)
    if shown is not None:
        parts.append(f'show="{shown}"')
    if reference:
        parts.append('reference="true"')
    return "<qqbot-cmd-input " + " ".join(parts) + " />"


def _encode_cmd_attr(name: str, value: str | None, *, required: bool) -> str | None:
    """urlencode 一个文字链属性值；`required=False` 且值为空时返回 None（输出时省略该属性）。

    长度按 **urlencode 前**的原文计 —— 官方「最大限制 100 字符」写在「传值时需要
    urlencode」之前，语义是字段值本身的长度；编码后中文会膨胀到 9 倍，平台是否另有
    编码后长度限制官方未写，本地不按编码后长度误伤。
    """
    if value is None:
        if required:
            raise ValueError(
                f"cmd_input 需要 {name}（点击后填进输入框的文本），收到 None；"
                "只想要展示文字、不需要可点项时，直接用 ctx.reply_markdown() 写正文"
            )
        return None
    raw = str(value).strip()
    if not raw:
        if required:
            raise ValueError(f"cmd_input 的 {name} 不能为空字符串")
        return None  # 选填属性给空白 = 没给，交给平台默认（show 默认取 text）
    if len(raw) > MAX_CMD_LEN:
        raise ValueError(
            f"cmd_input 的 {name} 超长（{len(raw)} 字符 > 官方上限 {MAX_CMD_LEN}）："
            f"{raw[:20]!r}…；把长说明放正文，标签文本只留指令本身"
        )
    return quote(raw, safe="/")
