"""私聊回复群消息发送者（官方 20261117）+ 用户信息接口（20261116）。

官方规则钉住三条：
- 群消息的 msg_id 可用于单聊发送接口（POST /v2/users/{user_openid}/messages）；
- 有效期与次数按**群消息规则**计算，且与群内回复**共用**次数上限；
- 群消息被动有效期 300 秒 → 3600 秒（同一批官方更新，本地护栏必须跟上）。

用户信息接口（GET /v2/users/{user_openid}/info）：SDK 1.0.2 没有，框架自实现，
鉴权/域名仍走 botpy `_http`。`_http` 超时**静默返回 None**，必须显式判失败。
"""

import asyncio
from types import SimpleNamespace

import pytest

from qqbot.framework.errors import QQBotFrameworkError, ReplyExhaustedError
from qqbot.framework.reply_manager import ReplyManager, _SCENE_PARAMS
from qqbot.framework.sender import MessageSender, PrivateReplyEvent
from qqbot.framework.user_info import UserInfoService


# ---------- 夹具 ----------

class FakeApi:
    """记录 post_c2c_message / post_group_message 调用参数的假 SDK。"""

    def __init__(self):
        self.c2c_calls: list[dict] = []
        self.group_calls: list[dict] = []

    async def post_c2c_message(self, **kw):
        self.c2c_calls.append(kw)
        return {"id": "C2C-OK", **kw}

    async def post_group_message(self, **kw):
        self.group_calls.append(kw)
        return {"id": "GROUP-OK", **kw}


def _group_event(msg_id="MSG1"):
    return SimpleNamespace(
        msg_id=msg_id, event_id=None, group_openid="G1",
        user_openid="U1", message_scene="group",
        event_type="GROUP_AT_MESSAGE_CREATE",
    )


def _sender():
    api = FakeApi()
    rm = ReplyManager()
    rm.create_context("MSG1", "GROUP_AT_MESSAGE_CREATE", "group")
    sender = MessageSender(api=api, reply_manager=rm)
    return sender, api, rm


# ---------- P0：群消息被动有效期 ----------

def test_group_reply_ttl_extended_to_3600():
    """官方 20261117：群消息被动回复有效期 300 → 3600 秒（本地护栏必须同步）。"""
    assert _SCENE_PARAMS["group"]["ttl"] == 3600
    assert _SCENE_PARAMS["c2c"]["ttl"] == 3600
    # 次数：管理群可到 50，但框架判定不了管理员身份，本地保守 5
    assert _SCENE_PARAMS["group"]["max_replies"] == 5


def test_group_reply_context_carries_new_ttl():
    rm = ReplyManager()
    ctx = rm.create_context("MSG-TTL", "GROUP_AT_MESSAGE_CREATE", "group")
    assert ctx.ttl == 3600


# ---------- P1：私聊回复群消息发送者 ----------

def test_reply_private_sends_to_sender_via_c2c_channel():
    """群消息 msg_id 作凭据走单聊接口：openid=发送者、msg_id=群消息凭据。"""
    sender, api, _ = _sender()
    result = asyncio.run(sender.reply_private(_group_event(), "你好"))
    assert result["id"] == "C2C-OK"
    assert len(api.c2c_calls) == 1
    call = api.c2c_calls[0]
    assert call["openid"] == "U1"  # 群事件里 user_openid 就是发送者 member_openid
    assert call["msg_id"] == "MSG1"  # 凭据是群消息的 msg_id
    assert call["msg_seq"] == 1


def test_reply_private_shares_counter_with_group_reply():
    """共用次数上限：群内回复与私聊回复共吃同一个 msg_id 的计数（5 次）。"""
    sender, api, _ = _sender()
    ev = _group_event()
    asyncio.run(sender.reply(ev, "群内 1"))       # 1
    asyncio.run(sender.reply_private(ev, "私聊 1"))  # 2
    asyncio.run(sender.reply(ev, "群内 2"))       # 3
    asyncio.run(sender.reply_private(ev, "私聊 2"))  # 4
    asyncio.run(sender.reply_private(ev, "私聊 3"))  # 5 —— 恰好用完
    assert len(api.c2c_calls) == 3
    # 第 6 次无论群内还是私聊都必须被本地护栏拦下
    with pytest.raises(ReplyExhaustedError):
        asyncio.run(sender.reply_private(ev, "第 6 次"))
    with pytest.raises(ReplyExhaustedError):
        asyncio.run(sender.reply(ev, "第 6 次"))
    assert len(api.c2c_calls) == 3  # 没有真的发出去


def test_reply_private_rejects_non_group_event():
    """单聊事件没有可用的群凭据，直接给出可执行的错误。"""
    sender, _, _ = _sender()
    c2c_ev = SimpleNamespace(
        msg_id="C2C1", event_id=None, group_openid=None,
        user_openid="U2", message_scene="c2c",
        event_type="C2C_MESSAGE_CREATE",
    )
    with pytest.raises(RuntimeError, match="群消息"):
        asyncio.run(sender.reply_private(c2c_ev, "hi"))


def test_reply_private_markdown_and_card_paths():
    """markdown 与 card 两条私聊路径都能走通（card 走 _http 旁路）。"""
    sender, api, _ = _sender()

    class CardHttp:
        async def request(self, route, **kw):
            assert "/v2/users/" in str(route.url) if hasattr(route, "url") else True
            return {"id": "CARD-OK"}

    asyncio.run(sender.reply_private_markdown(_group_event(), "**hi**"))
    assert api.c2c_calls[0]["msg_type"] == 2

    sender2, _, _ = _sender()
    sender2.api = SimpleNamespace(_http=CardHttp())
    result = asyncio.run(
        sender2.reply_private_card(_group_event(), "t", "d", "https://a.com", "https://b.com")
    )
    assert result["id"] == "CARD-OK"


def test_private_reply_event_projection():
    """投影只改 message_scene，其余属性透传（author / raw / group_openid）。"""
    ev = _group_event()
    ev.author = {"member_openid": "U1"}
    ev.raw = {"x": 1}
    p = PrivateReplyEvent(ev)
    assert p.message_scene == "c2c"
    assert p.user_openid == "U1"
    assert p.group_openid == "G1"
    assert p.msg_id == "MSG1"
    assert p.author == {"member_openid": "U1"}
    assert p.raw == {"x": 1}


# ---------- P2a：用户信息接口 ----------

class FakeUserInfoHttp:
    def __init__(self, results):
        self.calls = []
        self._results = list(results)

    async def request(self, route, **kw):
        self.calls.append(route)
        item = self._results.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def test_get_user_info_success():
    http = FakeUserInfoHttp([{"username": "小梦", "avatar_url": "https://a/x.png"}])
    svc = UserInfoService(api=SimpleNamespace(_http=http))
    info = asyncio.run(svc.get_user_info("U1"))
    assert info["username"] == "小梦"
    assert http.calls[0].url.endswith("/v2/users/U1/info")


def test_get_user_info_error_translated():
    from botpy.errors import ApiError

    http = FakeUserInfoHttp([ApiError("non-friend")])
    svc = UserInfoService(api=SimpleNamespace(_http=http))
    with pytest.raises(QQBotFrameworkError, match="获取用户信息失败"):
        asyncio.run(svc.get_user_info("U1"))


def test_get_user_info_timeout_returns_none_is_failure():
    """botpy _http 超时静默返回 None —— 必须显式判失败，不能当成查询成功。"""
    http = FakeUserInfoHttp([None])
    svc = UserInfoService(api=SimpleNamespace(_http=http))
    with pytest.raises(QQBotFrameworkError, match="未收到响应"):
        asyncio.run(svc.get_user_info("U1"))


def test_get_user_info_requires_api():
    svc = UserInfoService(api=None)
    with pytest.raises(RuntimeError, match="BotAPI"):
        asyncio.run(svc.get_user_info("U1"))
