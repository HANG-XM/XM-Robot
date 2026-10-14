"""命令解析：把消息文本解析为（命令名， 参数列表）。"""


def parse(content: str, prefix: str) -> tuple[str, list[str]] | None:
    """解析命令文本。

    "/echo hello world" -> ("echo", ["hello", "world"])
    非命令（不以 prefix 开头或命令名为空）返回 None。
    """
    if not content:
        return None
    text = content.strip()
    if not text.startswith(prefix):
        return None
    body = text[len(prefix):].strip()
    if not body:
        return None
    parts = body.split()
    return parts[0].lower(), parts[1:]
