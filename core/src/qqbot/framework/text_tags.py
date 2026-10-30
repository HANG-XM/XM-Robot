"""Markdown / 文本消息里的内嵌标签构造（官方「文本交互」页，2026-10-26 核对）。

官方把 @ 能力收敛成两个新标签，旧写法 `<@userid>` 与 `@everyone` **即将弃用**：

| 能力 | 标签 | 群聊生效条件 |
|---|---|---|
| @用户 | `<qqbot-at-user id="..." />` | **仅 markdown 消息**；`id` 填 `member_openid`（频道填 `user_openid`） |
| @全部成员 | `<qqbot-at-everyone />` | 文本消息与 markdown 消息都支持；机器人须为**该群管理员**，且**每个群每天仅 1 次**（自然日） |

两个最容易踩的坑（写在这里而不是只写文档，因为踩了不会有任何报错）：

1. `at_user()` 塞进 `ctx.reply()`（文本消息）里**不生效** —— 客户端会把这个标签当纯
   文本原样显示出来。群聊里 @ 用户只有 markdown 消息支持，必须走 `ctx.reply_markdown()`。
2. `AT_EVERYONE` 的次数限制是**平台按群按自然日**记的，框架不代管也不记忆；不满足
   「机器人是群管理员」时平台直接拒绝，不满足配额时同样拒绝，都只能由插件自己承担。
"""

# 破坏标签边界的字符：出现在 openid 里会截断属性值或提前闭合标签
_FORBIDDEN_CHARS = ('"', "<", ">")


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
