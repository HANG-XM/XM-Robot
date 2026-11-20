"""状态卡绘制：`render(data)` 把运行数据画成一张可爱的状态卡（PNG 字节）。

刻意不依赖框架任何模块 —— main.py 负责采集数据，本模块只吃一个纯数据 dict，
因此可以在测试里脱离框架单独渲染。

绘制约定：
- 2x 超采样后缩回 1x（LANCZOS）：Pillow 的基础 draw 没有抗锯齿，
  圆角/圆形直接画会有锯齿边，超采样是唯一不引依赖的解法。
- 字体走系统微软雅黑（Windows 必有），找不到时退 Pillow 内置字体。
"""

from __future__ import annotations

import io
import os
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont

SCALE = 2
W = 760
# 卡高随信息行数自适应：头部区到 y=178，每行 58px，底部脚注区 48px。
_HEADER_H = 178
_ROW_STEP = 58
_FOOTER_H = 48

# ---------- 字体（按候选顺序找第一个存在的，结果按字号缓存） ----------

_FONT_DIR = "C:/Windows/Fonts"
_REGULAR_CANDIDATES = ("msyh.ttc", "msyh.ttf", "simsun.ttc", "simhei.ttf")
_BOLD_CANDIDATES = ("msyhbd.ttc", "simhei.ttf")

_font_cache: dict[tuple[bool, int], ImageFont.FreeTypeFont] = {}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    key = (bold, size)
    if key in _font_cache:
        return _font_cache[key]
    candidates = _BOLD_CANDIDATES if bold else _REGULAR_CANDIDATES
    path = next((f"{_FONT_DIR}/{n}" for n in candidates if os.path.exists(f"{_FONT_DIR}/{n}")), None)
    if path:
        f = ImageFont.truetype(path, size * SCALE)
    else:
        f = ImageFont.load_default(size * SCALE)
    _font_cache[key] = f
    return f


# ---------- 调色板 ----------

INK = (59, 70, 100)       # 标题/数值
MUTED = (122, 133, 160)   # 标签/脚注
ACCENT = (108, 140, 255)  # 主色（机器人天线球）

# 连接状态 → (文案, 圆点色, 药丸底色)
_PILL = {
    "connected": ("已连接", (52, 192, 139), (231, 247, 239)),
    "connecting": ("连接中", (240, 166, 42), (253, 244, 227)),
    "disconnected": ("未连接", (235, 90, 90), (252, 232, 232)),
    "not_configured": ("未配置", (150, 158, 176), (238, 240, 245)),
}

# 每行图标芯片 → (底色, 图形色)
_CHIP = [(226, 235, 255), (86, 114, 235)]     # 蓝
_CHIP_GREEN = [(226, 246, 238), (44, 160, 118)]  # 绿
_CHIP_PURPLE = [(238, 230, 252), (150, 110, 220)]  # 紫
_CHIP_ORANGE = [(255, 240, 224), (222, 138, 60)]  # 橙
_CHIP_RED = [(252, 232, 232), (214, 92, 92)]  # 红（拦截）
_CHIP_GRAY = [(238, 240, 245), (122, 133, 160)]  # 灰（框架信息）


def format_uptime(seconds: float) -> str:
    """把秒数排成人类口径：3 天 2 小时 15 分 / 45 分钟 / 刚刚。"""
    s = max(int(seconds), 0)
    if s < 60:
        return "刚刚"
    minutes, _ = divmod(s, 60)
    days, rem = divmod(minutes, 24 * 60)
    hours, mins = divmod(rem, 60)
    parts: list[str] = []
    if days:
        parts.append(f"{days} 天")
    if hours:
        parts.append(f"{hours} 小时")
    if mins and not days:
        parts.append(f"{mins} 分钟")
    if not parts:
        parts.append(f"{hours} 小时")
    return " ".join(parts[:3]) if days else " ".join(parts)


# ---------- 图形元件 ----------


def _mascot(d: ImageDraw.ImageDraw, cx: int, top: int) -> None:
    """小机器人头像：天线 + 圆角方脸 + 眼睛 + 微笑 + 腮红。全部 1x 坐标。"""
    s = SCALE
    # 天线与顶球
    d.line([(cx * s, (top - 14) * s), (cx * s, top * s)], fill=(159, 180, 232), width=3 * s)
    d.ellipse([(cx - 7) * s, (top - 30) * s, (cx + 7) * s, (top - 16) * s], fill=ACCENT)
    # 脸
    d.rounded_rectangle(
        [(cx - 37) * s, top * s, (cx + 37) * s, (top + 66) * s],
        radius=20 * s, fill=(221, 231, 255), outline=(159, 180, 232), width=2 * s,
    )
    # 耳朵（两侧小圆）
    for ex in (cx - 37, cx + 37):
        d.ellipse([(ex - 5) * s, (top + 22) * s, (ex + 5) * s, (top + 38) * s], fill=(196, 209, 244))
    # 眼睛 + 高光
    for dx in (-15, 15):
        d.ellipse([(cx + dx - 6) * s, (top + 20) * s, (cx + dx + 6) * s, (top + 32) * s], fill=INK)
        d.ellipse([(cx + dx - 4) * s, (top + 22) * s, (cx + dx) * s, (top + 26) * s], fill=(255, 255, 255))
    # 微笑（弧线加粗，否则 2x 缩 1x 后只剩一条淡线）
    d.arc([(cx - 12) * s, (top + 32) * s, (cx + 12) * s, (top + 52) * s], start=15, end=165,
          fill=INK, width=4 * s)
    # 腮红
    for dx in (-27, 27):
        d.ellipse([(cx + dx - 6) * s, (top + 40) * s, (cx + dx + 6) * s, (top + 50) * s],
                  fill=(255, 183, 197))


def _pill(d: ImageDraw.ImageDraw, x_right: int, y: int, state: str) -> None:
    """右上角连接状态药丸：圆点 + 文案。"""
    label, dot, bg = _PILL.get(state, ("未知", (150, 158, 176), (238, 240, 245)))
    s = SCALE
    f = _font(17, bold=True)
    tw = d.textlength(label, font=f)
    h = 34
    x0 = x_right - int(tw / s) - 34
    d.rounded_rectangle([x0 * s, y * s, x_right * s, (y + h) * s], radius=17 * s, fill=bg)
    d.ellipse([(x0 + 14) * s, (y + 13) * s, (x0 + 26) * s, (y + 25) * s], fill=dot)
    d.text(((x0 + 34) * s, (y + h / 2) * s), label, font=f, fill=INK, anchor="lm")


def _chip_icon(d: ImageDraw.ImageDraw, cx: int, cy: int, kind: str, colors: tuple) -> None:
    """40px 圆角芯片 + 白描图形。kind: clock / bubble / plane / puzzle。"""
    bg, fg = colors
    s = SCALE
    d.rounded_rectangle([(cx - 20) * s, (cy - 20) * s, (cx + 20) * s, (cy + 20) * s],
                        radius=12 * s, fill=bg)
    if kind == "clock":
        d.ellipse([(cx - 11) * s, (cy - 11) * s, (cx + 11) * s, (cy + 11) * s],
                  outline=fg, width=3 * s)
        d.line([(cx * s, (cy - 6) * s), (cx * s, cy * s)], fill=fg, width=3 * s)
        d.line([(cx * s, cy * s), ((cx + 5) * s, (cy + 4) * s)], fill=fg, width=3 * s)
    elif kind == "bubble":
        # 实心气泡 + 左下小尾巴（描边版尾巴和气泡衔接处会有缺口，实心最干净）
        d.rounded_rectangle([(cx - 12) * s, (cy - 10) * s, (cx + 12) * s, (cy + 5) * s],
                            radius=6 * s, fill=fg)
        d.polygon([((cx - 9) * s, (cy + 3) * s), ((cx - 13) * s, (cy + 13) * s),
                   ((cx + 1) * s, (cy + 5) * s)], fill=fg)
        # 气泡内三个白点
        for dx in (-6, 0, 6):
            d.ellipse([(cx + dx - 2) * s, (cy - 5) * s, (cx + dx + 2) * s, (cy - 1) * s],
                      fill=(255, 255, 255))
    elif kind == "plane":
        d.polygon([((cx - 12) * s, (cy + 10) * s), ((cx + 13) * s, cy * s),
                   ((cx - 12) * s, (cy - 10) * s), ((cx - 4) * s, cy * s)], fill=fg)
    elif kind == "puzzle":
        d.rounded_rectangle([(cx - 12) * s, (cy - 12) * s, (cx + 2) * s, (cy + 2) * s],
                            radius=4 * s, outline=fg, width=3 * s)
        d.rounded_rectangle([(cx - 2) * s, (cy - 2) * s, (cx + 12) * s, (cy + 12) * s],
                            radius=4 * s, outline=fg, width=3 * s)
    elif kind == "arrow":
        # 双向箭头：收 / 发构成
        d.line([(cx - 12) * s, cy * s, (cx + 12) * s, cy * s], fill=fg, width=3 * s)
        d.polygon([((cx - 12) * s, cy * s), ((cx - 5) * s, (cy - 6) * s),
                   ((cx - 5) * s, (cy + 6) * s)], fill=fg)
        d.polygon([((cx + 12) * s, cy * s), ((cx + 5) * s, (cy - 6) * s),
                   ((cx + 5) * s, (cy + 6) * s)], fill=fg)
    elif kind == "shield":
        # 盾牌：拦截
        d.polygon([((cx - 11) * s, (cy - 10) * s), ((cx + 11) * s, (cy - 10) * s),
                   ((cx + 11) * s, (cy + 2) * s), (cx * s, (cy + 13) * s),
                   ((cx - 11) * s, (cy + 2) * s)], fill=fg)
        d.line([(cx - 4) * s, cy * s, (cx - 1) * s, (cy + 4) * s],
               fill=(255, 255, 255), width=3 * s)
        d.line([(cx - 1) * s, (cy + 4) * s, (cx + 5) * s, (cy - 4) * s],
               fill=(255, 255, 255), width=3 * s)
    elif kind == "gear":
        # 齿轮：外圈齿 + 中孔（齿用 4 根短线示意，避免多边形齿数太多画糊）
        d.ellipse([(cx - 9) * s, (cy - 9) * s, (cx + 9) * s, (cy + 9) * s],
                  outline=fg, width=3 * s)
        d.ellipse([(cx - 3) * s, (cy - 3) * s, (cx + 3) * s, (cy + 3) * s], fill=fg)
        for dx, dy in ((0, -1), (0, 1), (-1, 0), (1, 0)):
            d.line([((cx + dx * 9) * s, (cy + dy * 9) * s),
                    ((cx + dx * 13) * s, (cy + dy * 13) * s)], fill=fg, width=3 * s)


# ---------- 主渲染 ----------


def render(data: dict) -> bytes:
    """把运行数据画成状态卡，返回 PNG 字节。卡高随信息行数自适应。

    data 键（缺省安全，全部有兜底值）：
        bot_name / bot_state / uptime_seconds /
        today_messages / total_messages / total_in / total_out /
        today_blocked / today_active / active_limit /
        plugins_enabled / plugins_disabled /
        framework_version / python_version / version
    """
    bot_name = data.get("bot_name") or "小梦机器人"
    bot_state = str(data.get("bot_state") or "not_configured")
    today = int(data.get("today_messages") or 0)
    total = int(data.get("total_messages") or 0)
    total_in = int(data.get("total_in") or 0)
    total_out = int(data.get("total_out") or 0)
    blocked = int(data.get("today_blocked") or 0)
    active = int(data.get("today_active") or 0)
    limit = int(data.get("active_limit") or 0)
    en = int(data.get("plugins_enabled") or 0)
    dis = int(data.get("plugins_disabled") or 0)
    framework = str(data.get("framework_version") or "?")
    pyver = str(data.get("python_version") or "?")
    version = str(data.get("version") or "?")

    # 信息行（kind / 标签 / 数值 / 芯片配色）
    rows = [
        ("clock", "运行时长", format_uptime(float(data.get("uptime_seconds") or 0)), _CHIP),
        ("bubble", "今日消息", f"{today:,} 条 · 累计 {total:,} 条", _CHIP_GREEN),
        ("arrow", "收发构成", f"收 {total_in:,} · 发 {total_out:,}", _CHIP_GREEN),
        ("plane", "今日主动消息", f"{active} / {limit} 条", _CHIP_PURPLE),
        ("shield", "今日拦截", f"{blocked:,} 条（黑名单）", _CHIP_RED),
        ("puzzle", "插件", f"{en} 个启用 · {dis} 个停用", _CHIP_ORANGE),
        ("gear", "框架", f"v{framework} · Python {pyver}", _CHIP_GRAY),
    ]

    s = SCALE
    H = _HEADER_H + len(rows) * _ROW_STEP + _FOOTER_H

    # 背景竖向渐变（1px 列画好再拉伸，逐行画线太慢）
    top_c, bot_c = (233, 240, 255), (247, 251, 255)
    col = Image.new("RGB", (1, H * s))
    col.putdata([
        tuple(int(a + (b - a) * y / (H * s - 1)) for a, b in zip(top_c, bot_c))
        for y in range(H * s)
    ])
    img = col.resize((W * s, H * s))
    d = ImageDraw.Draw(img)

    # 主卡片
    d.rounded_rectangle([16 * s, 16 * s, (W - 16) * s, (H - 16) * s],
                        radius=26 * s, fill=(255, 255, 255),
                        outline=(222, 231, 250), width=s)

    # 头部：机器人 + 标题 + 副标题 + 状态药丸
    _mascot(d, 92, 64)
    d.text((152 * s, 58 * s), "机器人状态卡", font=_font(30, bold=True), fill=INK, anchor="ls")
    d.text((152 * s, 108 * s), bot_name, font=_font(18), fill=MUTED, anchor="ls")
    _pill(d, W - 48, 62, bot_state)

    # 分隔线
    d.line([(48 * s, 158 * s), ((W - 48) * s, 158 * s)], fill=(238, 242, 250), width=s)

    # 信息行：图标芯片 + 左标签 + 右数值
    y = _HEADER_H + 18
    for kind, label, value, colors in rows:
        cy = y + 20
        _chip_icon(d, 68, cy, kind, colors)
        d.text((108 * s, cy * s), label, font=_font(19), fill=MUTED, anchor="lm")
        tw = d.textlength(value, font=_font(21, bold=True))
        d.text(((W - 56) * s - tw, cy * s), value, font=_font(21, bold=True), fill=INK, anchor="lm")
        y += _ROW_STEP

    # 脚注
    now = datetime.now().strftime("%m-%d %H:%M")
    foot = f"生成于 {now} · status_card v{version}"
    d.text(((W // 2) * s, (H - 40) * s), foot, font=_font(15), fill=MUTED, anchor="mm")

    img = img.resize((W, H), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()
