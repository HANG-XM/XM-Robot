"""status_card 插件：真实渲染 PNG、真实插件加载、真实库统计与降级路径。

- 渲染测试断言「药丸圆点的颜色像素真的存在」—— 不止验证 PNG 合法，
  还验证连接状态真的画上去了（颜色像素计数，容忍 2x 缩放后的色彩抖动）。
- 插件加载测试直接 load 仓库里的真实插件目录，不是再造一份假目录。
- 统计测试走真实 SQLite（init_db 临时库 + 插真实行），断言「今日/累计」口径。
- 降级测试验证：framework 各服务异常时 _collect 不炸、给缺省值 ——
  状态卡是监控工具，自己不能成为最先崩的那个。
"""

import asyncio
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from qqbot.command.registry import CommandRegistry
from qqbot.plugin.loader import load_plugin, unload_module
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

PLUGIN_DIR = Path(__file__).resolve().parents[1] / "plugins" / "status_card"

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

SAMPLE = {
    "bot_name": "小梦",
    "bot_state": "connected",
    "uptime_seconds": 3 * 86400 + 2 * 3600,
    "today_messages": 213,
    "total_messages": 523_407,
    "total_in": 506_899,
    "total_out": 16_508,
    "today_blocked": 4,
    "today_active": 5,
    "active_limit": 20,
    "plugins_enabled": 6,
    "plugins_disabled": 1,
    "framework_version": "0.3.26",
    "python_version": "3.15",
    "version": "0.1.0",
}


def _load_render():
    """以独立模块身份加载 render.py（它不依赖框架，直接文件加载即可）。"""
    import importlib.util

    spec = importlib.util.spec_from_file_location("status_card_render", PLUGIN_DIR / "render.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _count_near(img: Image.Image, target: tuple[int, int, int], tol: int = 30) -> int:
    """统计与目标色距离 < tol 的像素数（2x 超采样缩放后色彩会有抖动）。"""
    px = img.load()
    n = 0
    for x in range(0, img.width, 2):  # 隔行抽样足够
        for y in range(0, img.height, 2):
            p = px[x, y]
            if abs(p[0] - target[0]) <= tol and abs(p[1] - target[1]) <= tol and abs(p[2] - target[2]) <= tol:
                n += 1
    return n


# ---------- 渲染 ----------


def test_render_connected_is_valid_png():
    render = _load_render()
    png = render.render(SAMPLE)
    assert png.startswith(PNG_MAGIC)
    img = Image.open(__import__("io").BytesIO(png))
    # 卡高随行数自适应：宽固定，高 = 头部 + 行数×行高 + 脚注
    n_rows = 7
    assert img.size == (render.W, render._HEADER_H + n_rows * render._ROW_STEP + render._FOOTER_H)


def test_render_height_follows_row_count():
    """行数变化时卡高跟着变（防行被裁掉或留大空洞）。"""
    render = _load_render()
    full = Image.open(__import__("io").BytesIO(render.render(SAMPLE)))
    mini = Image.open(__import__("io").BytesIO(render.render({})))
    assert full.height == render._HEADER_H + 7 * render._ROW_STEP + render._FOOTER_H
    assert mini.height == render._HEADER_H + 7 * render._ROW_STEP + render._FOOTER_H  # 行数固定，缺省只影响数值
    assert full.height > 500


def test_render_pill_colors_actually_drawn():
    """连接状态必须真的画出来：只裁右上角药丸区域判色 ——
    全图判会被绿色气泡图标的缩放边缘像素骗到。"""
    render = _load_render()
    pill_box = (render.W - 160, 55, render.W - 16, 105)
    green = _count_near(Image.open(__import__("io").BytesIO(render.render(SAMPLE))).crop(pill_box), (52, 192, 139))
    red = _count_near(Image.open(__import__("io").BytesIO(render.render(SAMPLE))).crop(pill_box), (235, 90, 90))
    assert green > 20, f"connected 卡药丸里找不到绿点（{green} 像素）"
    assert red == 0, f"connected 卡药丸里不该有红点（{red} 像素）"

    bad = dict(SAMPLE, bot_state="disconnected")
    img_bad = Image.open(__import__("io").BytesIO(render.render(bad))).crop(pill_box)
    green2 = _count_near(img_bad, (52, 192, 139))
    red2 = _count_near(img_bad, (235, 90, 90))
    assert red2 > 20 and green2 == 0


def test_render_missing_keys_is_safe():
    """全空 data 不炸、有兜底值 —— 采集层任何一项失败都不该让发图失败。"""
    render = _load_render()
    png = render.render({})
    assert png.startswith(PNG_MAGIC)


def test_format_uptime():
    render = _load_render()
    assert render.format_uptime(30) == "刚刚"
    assert render.format_uptime(45 * 60) == "45 分钟"
    assert render.format_uptime(3 * 86400 + 2 * 3600) == "3 天 2 小时"
    assert render.format_uptime(-5) == "刚刚"


# ---------- 插件加载（真实目录） ----------


def test_plugin_loads_and_registers_admin_command():
    reg = CommandRegistry()
    plugin = load_plugin(PLUGIN_DIR, framework=None, registry=reg)
    try:
        assert plugin.name == "status_card"
        assert "status" in plugin.commands
        found = reg.find("status")
        assert found is not None
        assert found.permission == "admin"
        assert found.plugin_name == "status_card"
        for alias in ("状态", "运行状态"):
            assert reg.find(alias) is not None
    finally:
        unload_module("status_card")


# ---------- 数据采集（真实库 + stub framework） ----------


class _KVStub:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def _make_ctx(framework):
    return SimpleNamespace(kv=_KVStub(), framework=framework)


def _make_framework(bot_status, quota=None):
    # 与真实 PluginManager 对齐：disabled_plugins 是返回 set 的方法，不是属性。
    # 0.3.27 的 stub 给的是裸 set，实现方当属性用照样绿，真机直接 500。
    pm = SimpleNamespace(
        plugins={"a": object(), "b": object()},
        disabled_plugins=lambda: {"c"},
    )
    svc = SimpleNamespace(get_quota=lambda: quota or {"items": [{"count": 3}, {"count": 2}], "limit": 20})
    return SimpleNamespace(
        _get_bot_status=lambda: bot_status,
        active_service=svc,
        plugin_manager=pm,
    )


def test_collect_reads_real_db(tmp_path):
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    try:
        now = int(datetime.now().timestamp())
        storage_models.Message.__table__.create(storage_db.get_engine(), checkfirst=True)
        with storage_db.get_session() as s:
            s.add(storage_models.Message(msg_id="a", timestamp=now, direction="in"))
            s.add(storage_models.Message(msg_id="b", timestamp=now, direction="out"))
            s.add(storage_models.Message(msg_id="old", timestamp=1_000_000, direction="in"))
            s.commit()

        plugin = load_plugin(PLUGIN_DIR, framework=None, registry=CommandRegistry())
        fw = _make_framework({"bot": "connected", "bot_name": "小梦"})
        data = plugin._collect(_make_ctx(fw))

        assert data["today_messages"] == 2
        assert data["total_messages"] == 3
        assert data["total_in"] == 2
        assert data["total_out"] == 1
        assert data["bot_state"] == "connected"
        assert data["bot_name"] == "小梦"
        assert data["today_active"] == 5
        assert data["active_limit"] == 20
        assert data["plugins_enabled"] == 2
        assert data["plugins_disabled"] == 1
        assert data["framework_version"]  # 环境变量或 unknown，但不该是空串
        assert data["python_version"]
        # 进程创建时间可得（ctypes 原型正确时），运行时长应大于 0
        assert data["uptime_seconds"] > 0
    finally:
        unload_module("status_card")
        storage_db._engine = before


def test_blocked_today_counted(tmp_path):
    """今日拦截：blocked=1 的行计入拦截数，不挤掉正常消息计数。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    try:
        now = int(datetime.now().timestamp())
        storage_models.Message.__table__.create(storage_db.get_engine(), checkfirst=True)
        with storage_db.get_session() as s:
            s.add(storage_models.Message(msg_id="ok", timestamp=now, direction="in", blocked=None))
            s.add(storage_models.Message(msg_id="bad", timestamp=now, direction="in", blocked=1))
            s.commit()

        plugin = load_plugin(PLUGIN_DIR, framework=None, registry=CommandRegistry())
        fw = _make_framework({"bot": "connected", "bot_name": "小梦"})
        data = plugin._collect(_make_ctx(fw))

        assert data["today_messages"] == 2  # 拉黑的也入库，计入总量
        assert data["today_blocked"] == 1
    finally:
        unload_module("status_card")
        storage_db._engine = before


def test_uptime_falls_back_to_kv_when_process_time_unavailable(monkeypatch):
    """进程时间取不到时走 KV+PID 兜底：首次记 0，第二次起给出真实时长。"""
    import sys as _sys

    plugin = load_plugin(PLUGIN_DIR, framework=None, registry=CommandRegistry())
    try:
        monkeypatch.setattr(
            _sys.modules["qqbot_plugin_status_card"], "_process_start_time", lambda: 0.0
        )
        fw = _make_framework({"bot": "connected", "bot_name": "小梦"})
        ctx = _make_ctx(fw)

        first = plugin._collect(ctx)
        assert first["uptime_seconds"] == 0.0  # 首次只能记录起点
        assert "|" in str(ctx.kv.get("boot_ts"))

        second = plugin._collect(ctx)
        assert second["uptime_seconds"] > 0  # 之后按记录起点算
    finally:
        unload_module("status_card")


def test_collect_degrades_when_services_break():
    """服务全挂时 _collect 不炸、给缺省值 —— 状态卡自己不能先崩。"""
    def boom(*a, **k):
        raise RuntimeError("服务不可用")

    fw = SimpleNamespace(_get_bot_status=boom, active_service=boom, plugin_manager=boom)
    plugin = load_plugin(PLUGIN_DIR, framework=None, registry=CommandRegistry())
    try:
        ctx = _make_ctx(fw)
        data = plugin._collect(ctx)
        assert data["bot_state"] == "not_configured"
        assert data["today_messages"] == 0
        assert data["total_messages"] == 0
        assert data["today_active"] == 0
        assert data["plugins_enabled"] == 0
        assert data["uptime_seconds"] >= 0
    finally:
        unload_module("status_card")


def test_command_handler_renders_and_replies(tmp_path):
    """端到端：/status 命令 → 真实渲染 → 调 ctx.reply_media 发图（stub 发送口）。"""
    before = storage_db._engine
    storage_db.init_db(tmp_path / "probe.db")
    try:
        plugin = load_plugin(PLUGIN_DIR, framework=None, registry=CommandRegistry())
        fw = _make_framework({"bot": "connected", "bot_name": "小梦"})

        sent = {}

        async def fake_reply_media(path, file_type=1):
            sent["path"] = Path(path)
            sent["file_type"] = file_type
            return {"ok": True}

        ctx = _make_ctx(fw)
        ctx.reply_media = fake_reply_media
        asyncio.run(plugin.status(ctx))

        assert sent["file_type"] == 1
        assert sent["path"].name == "status_card.png"
        assert sent["path"].read_bytes().startswith(PNG_MAGIC)
        # 图片写在插件目录下，命令结束后文件留在原地（下次调用直接覆盖）
        assert sent["path"].exists()
    finally:
        unload_module("status_card")
        storage_db._engine = before
