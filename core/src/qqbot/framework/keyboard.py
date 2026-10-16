"""内嵌键盘（消息按钮）构造与本地校验。

官方结构（bot.qq.com「发送群聊消息」schema，2026-10 核对）是四层嵌套：

    keyboard = {"content": {"rows": [{"buttons": [ {...}, ... ]}]}}

插件手写这个结构既啰嗦又容易踩字段坑，所以框架提供一个扁平 builder：
**每行是一个按钮 list，每个按钮是一个 dict**（见 `build_keyboard` 的文档）。

本地只校验官方文档**明写**的规则，不凭猜测加限制：

| 规则 | 出处 |
|---|---|
| `label` 必填、≤ 10 字符 | 官方：「按钮文字，最多 10 字符」 |
| `action.type` ∈ {0,1,2}；type=1/2 时 `data` 必填 | 官方「Action」字段表 |
| 行数 / 列数上限 | **官方未写明**（只给了错误码 `40034029` 内联键盘行/列超限）→ 本地**不设限**，超限由平台拒绝，避免本地误伤合法布局 |
"""

from typing import Any

# 官方：「按钮文字，最多 10 字符」
MAX_LABEL_LEN = 10

# 官方 Action.type：0 跳转 / 1 回调 / 2 指令
_VALID_ACTION_TYPES = (0, 1, 2)

# 官方：「data string 否 回调数据。type=1/2 时必填」
_DATA_REQUIRED_TYPES = (1, 2)


def build_keyboard(rows: list[list[dict]]) -> dict:
    """把扁平的按钮行转成官方 keyboard 载荷。

    参数 `rows` 形如（一行一个 list，行内从左到右）：

    ```python
    [
        [{"label": "签到", "data": "/签到"}],
        [{"label": "查询", "data": "/查询"}, {"label": "帮助", "data": "/帮助"}],
    ]
    ```

    每个按钮 dict 支持的键（取值全部来自官方文档，未列出的官方字段请用 `raw` 之外
    的方式直接写在这个 dict 里 —— 本函数只挑下面这些键，其余忽略）：

    | 键 | 默认 | 说明 |
    |---|---|---|
    | `label` | **必填** | 按钮文字，≤ 10 字符 |
    | `data` | — | 回调数据 / 要插入输入框的指令；`type=1`/`2` 时**必填** |
    | `type` | `2` | 0=跳转，1=回调，2=指令（在输入框插入 `@bot data`） |
    | `style` | `0` | 0 灰色线框，1 蓝色线框，3 白底红字，4 蓝底白字 |
    | `visited_label` | 同 `label` | 点击后显示的文字 |
    | `permission` | `{"type": 2}` | 0=指定用户，1=管理员，2=所有人 |
    | `id` | 自动生成 | 同一键盘内唯一 |
    | `group_id` | — | 同组内一个按钮被点后其余变灰（**仅 `type=1` 生效**） |
    | `enter` | — | 指令按钮：点击后直接发送（**仅单聊**） |
    | `reply` | — | 指令按钮：指令是否带引用回复 |
    | `unsupport_tips` | — | 版本过低时的提示文案 |
    | `modal` | — | 二次确认弹窗（`content` ≤ 40 字符且不能含 URL） |

    Returns:
        可直接传给 `ctx.reply_buttons()` / `sender.reply_markdown(keyboard=...)` 的 dict。

    Raises:
        ValueError: `label` 缺失/超长、`type` 非法、`type=1|2` 缺 `data`。
    """
    if not rows:
        raise ValueError("至少需要一行按钮（rows 为空）")
    built_rows: list[dict] = []
    for row_index, row in enumerate(rows):
        if not row:
            raise ValueError(f"第 {row_index + 1} 行没有任何按钮")
        built_rows.append(
            {"buttons": [_build_button(spec, row_index, i) for i, spec in enumerate(row)]}
        )
    return {"content": {"rows": built_rows}}


def _build_button(spec: dict, row: int, col: int) -> dict:
    """单个按钮：扁平 dict -> 官方 Button 结构（含本地校验）。"""
    where = f"第 {row + 1} 行第 {col + 1} 个按钮"
    if not isinstance(spec, dict):
        raise ValueError(f"{where}必须是 dict，收到 {type(spec).__name__}")

    label = spec.get("label")
    if not label:
        raise ValueError(f"{where}缺少 label（按钮文字）：{spec!r}")
    label = str(label)
    if len(label) > MAX_LABEL_LEN:
        raise ValueError(
            f"{where}的文字超长（{len(label)} 字符 > 官方上限 {MAX_LABEL_LEN}）：{label!r}；"
            "请缩短按钮文字，长文案放在消息正文里"
        )

    action_type = spec.get("type", 2)
    if action_type not in _VALID_ACTION_TYPES:
        raise ValueError(
            f"{where}的 action.type 只能是 0（跳转）/ 1（回调）/ 2（指令），"
            f"收到 {action_type!r}"
        )

    data = spec.get("data")
    if action_type in _DATA_REQUIRED_TYPES and not data:
        raise ValueError(
            f"{where}（{label!r}）type={action_type} 必须提供 data"
            "（官方：data『type=1/2 时必填』）"
        )

    action: dict[str, Any] = {
        "type": action_type,
        "permission": spec.get("permission") or {"type": 2},
    }
    if data is not None:
        action["data"] = data
    for key in ("unsupport_tips", "enter", "reply", "anchor", "modal"):
        if key in spec and spec[key] is not None:
            action[key] = spec[key]

    render: dict[str, Any] = {"label": label, "style": spec.get("style", 0)}
    if spec.get("visited_label"):
        render["visited_label"] = spec["visited_label"]

    button: dict[str, Any] = {
        "id": spec.get("id") or f"btn_{row}_{col}",
        "render_data": render,
        "action": action,
    }
    if spec.get("group_id"):
        button["group_id"] = spec["group_id"]
    return button
