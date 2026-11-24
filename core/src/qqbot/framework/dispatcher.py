"""消息分发器：创建回复上下文、发布事件、解析并执行插件命令。"""

import re
import time
from dataclasses import dataclass, replace
from typing import Any

from sqlmodel import select

from qqbot.command.parser import parse
from qqbot.framework.bus import EventBus
from qqbot.framework.events import EVENT_INTERACTION_CREATE
from qqbot.framework.normalizer import (
    EVENT_GROUP_AT,
    MessageEvent,
    dump_author,
    dump_media,
)
from qqbot.framework.notify import publish_notify
from qqbot.framework.reply_manager import ReplyManager
from qqbot.framework.sender import event_scene, reply_credential
from qqbot.logging import get_logger
from qqbot.plugin import permission
from qqbot.plugin.context import PluginContext
from qqbot.storage import db as storage_db
from qqbot.storage import models as storage_models

log = get_logger("dispatcher")

# 需要回应的互动类型：官方「仅 type=11（消息按钮）和 type=12（快捷菜单）需要调用
# PUT /interactions/{interaction_id} 回应；其他类型（消息反馈 / 清空会话 / 进出故事集 /
# 切换模型 / 授权等）无需回应」。
_INTERACTION_ACK_TYPES = (11, 12)


# 平台的 @ 段形态：'<@' + openid + '>'。平台在「接收所有消息」的群里**不剥**
# @机器人 —— 实测 content = '<@4CAF…> /menu'，事件是 GROUP_MESSAGE_CREATE，
# 且全程没有 GROUP_AT_MESSAGE_CREATE。
# ★ '<@all>'（@全体成员）**不在此列**：不剥、也不算 @ 机器人（前瞻 (?!all>) 排除）。
# findall 捕获 openid（供 at_bot 判定）；sub 用它删段，顺带吃掉段前一个空格
# （防双空格：'转账 <@OBJ> 100' → '转账 100'），两端再由函数内 strip 收尾。
_MENTION_TOKEN = re.compile(r" ?<@(?!all>)([^>\s]{1,64})>")


def _is_bot_mention(oid: str, bot_ids: set[str], mention_ids: set[str]) -> bool:
    """判断被 @ 的 openid 是不是机器人。两条依据任一成立即可。

    1. 平台在 mentions 项里给了 `bot: True`；
    2. 该 openid **不在** mentions 里 —— 人被 @ 一定会进 mentions（要收通知），
       机器人自己不进去。所以「content 里有、mentions 里没有」只可能是机器人
       （或 @全体成员 `<@all>`）。
    """
    return oid in bot_ids or oid not in mention_ids


def _strip_bot_mentions(content: str, event: MessageEvent) -> tuple[str, bool]:
    """剥掉**全部** @openid 段(开头连续段 + 正文中段)，不剥离(@all)，返回 (新文本, 本条是否 @ 了机器人)。

    例：'<@机器人openid> / 你好 <@对象openid>' → ('/ 你好', True)
        '<@机器人openid> <@对象openid> / 你好 <@对象openid>' → ('/ 你好', True)
        '<@机器人openid> <@对象openid> / 转账 100 <@对象openid>' → ('/ 转账 100', True)
        '<@对象openid> / 转账 100 <@对象openid>' → ('/ 转账 100', False)
        '<@对象openid> / 转账 100 <@对象openid> <@机器人openid>' → ('/ 转账 100', True)
    契约：**返回的文本不含任何 <@openid> 段（<@all> 原样保留）**；@ 到的人的信息
    只走 event.mentions，插件不从文本里解析 @。
    """
    # 一遍 findall 收齐全部 @ 段的 openid（开头+中段都在内，句中 @ 机器人也算 at_bot）
    ids = _MENTION_TOKEN.findall(content or "")
    # 一遍 sub 删掉全部 @ 段（含 <@all>；顺带吃掉段前一个空格），再收掉两端空白。
    # 只有「<@...>」平台形态才算 @ 段；用户手打的纯文本 '@张三' 不碰。
    rest = _MENTION_TOKEN.sub("", content or "").strip()
    bot_ids = set(event.bot_mentions or [])      # 平台明确标记 bot:True 的集合
    mention_ids = set(event.mentions or [])      # 平台 mentions 全集（人类为主）
    at_bot = any(_is_bot_mention(oid, bot_ids, mention_ids) for oid in ids)
    # any() = 只要有一个 @ 的是机器人就算命中；判定规则见 _is_bot_mention 注释
    return rest, at_bot


def _record_command_use(plugin_name: str, command: str) -> None:
    """命令使用统计 upsert（plugin+command 唯一）：count+1、last_used_at=now。

    由 dispatcher 在权限检查通过之后、调用 handler 之前调用——**全框架唯一计数点**
    （slash 兜底 / 配置前缀双路径都汇聚到 _run_command，不会重复计数）。
    写库异常由调用方兜底（log.warning，不影响命令执行）。
    """
    now = int(time.time())
    with storage_db.get_session() as session:
        row = session.exec(
            select(storage_models.CommandStat).where(
                storage_models.CommandStat.plugin == plugin_name,
                storage_models.CommandStat.command == command,
            )
        ).first()
        if row is None:
            session.add(
                storage_models.CommandStat(
                    plugin=plugin_name, command=command, count=1, last_used_at=now
                )
            )
        else:
            row.count += 1
            row.last_used_at = now
        session.commit()


@dataclass
class DispatchResult:
    """一次分发的结果。

    matched：执行的命令名（未命中命令为 None）
    sent：**命令处理器是否执行成功**（= handler 未抛异常）。注意它**不代表「消息已送达 QQ」**：
          插件 handler 内部是否真的发出去了、发了几条，这里看不到；
          「发送失败」在 handler 里被 try/except 吃掉后，这里仍会是 True。
    error：失败原因（权限不足 / 插件已禁用 / 插件异常等），成功或未命中时为 None
    """

    matched: str | None = None
    sent: bool = False
    error: str | None = None


class Dispatcher:
    """消息分发器。

    持有 bus、reply_manager、plugin_manager（阶段三注入）、settings。
    framework 属性由 app 组装完成后反注（用于构造 PluginContext）。
    """

    def __init__(
        self,
        bus: EventBus,
        reply_manager: ReplyManager,
        plugin_manager: Any = None,
        settings: Any = None,
        blacklist: Any = None,
    ) -> None:
        self.bus = bus
        self.reply_manager = reply_manager
        self.plugin_manager = plugin_manager
        self.settings = settings
        self.blacklist = blacklist
        self.framework: Any = None

    async def dispatch(self, event: MessageEvent) -> DispatchResult:
        """分发消息事件，返回 DispatchResult（含命中命令、执行状态与失败原因）。

        ══════════════════════════════════════════════════════════════════
        【整段地图】一条消息从上到下走 8 站，没有循环、没有回调，
        顺着往下读就是它的一生。以群里发「@小梦 /签到」为例：

            安检    a0    是机器人自己发的吗？→ 是就丢弃，整段结束
                    a0.5  发消息的人/群在黑名单吗？→ 入库打标记、只发 message.blocked，
                          不处理（不进总线、不匹配命令），整段结束
            识别    a1    剥掉全部「@小梦」段（开头 + 正文中段；<@all> 原样保留）
                          → body   = 剥完 @ 的干净正文，如 '/签到'
                          → at_bot = 这条 @ 了机器人吗（开头或句中 @ 都算）
            记账    a     给 msg_id 建「被动回复额度」
                          （QQ 平台限制：凭这条消息最多被动回复 4~5 条）
                    b     把【原文】写进 messages 表
                          （消息流里显示用户原话 '@小梦 /签到' 靠它）
            加工    c     算命令前缀、剥掉它 → 发到总线
                          （订阅消息的插件走这条路：ai_reply / 鲸鱼 AI 在这里）
            命令路  d     拿 body 去命令注册表匹配，命中才有下面三站
                          （命令插件走这条路：xm 的签到/背包/商店在这里）
                    e1    再剥一次前缀，造出插件工具包 ctx
                    f     权限检查
                    g     执行命令本体
        ══════════════════════════════════════════════════════════════════

        【读懂全部 if 的钥匙】整段代码每个分支只围绕三个变量：
            at_bot —— 这条 @ 机器人了吗？            （a1 算出，后面只读）
            prefix —— 命令前缀是什么？                （c 段算一遍，d 段又算一遍）
            parsed —— 按前缀解析出的「命令名+参数」在注册表里有吗？（d 查出）

        【已知毛边（如实标注，改不改等拍板）】
            ★「剥前缀」这件事在 3 处各做了一遍：
                c 段  —— 给总线剥（决定 ai_reply 收到什么）
                d 段  —— slash_fallback 先按配置解析、失败再按 '/' 重试（两次试错）
                e1 段 —— 给命令体再剥一次（和 c 剥的是同一个前缀）
              三处的规则几乎一样但不共享结果，这是本函数「看起来乱」的唯一根源；
              其余 7 站都是直线，顺着读即可。
        """
        # a0. 机器人自己发的消息整条丢弃：不建回复上下文、不写库、不发布总线、
        #     不匹配命令。platform 在 author 里给了 bot 标记（实测本机库里就有别的
        #     机器人被当普通消息入库，随后被违禁词扫到）。
        if (event.author or {}).get("bot") is True:
            log.debug("丢弃机器人消息：user={} event={}", event.user_openid, event.event_type)
            return DispatchResult()

        # a0.5 黑名单命中：**入库但不处理**（0.3.24 起）。
        #      以前是整条丢弃——消息流里完全看不出有人在被拦，用户只能看到
        #      「机器人在群里明明在线却一句话不回」。现在拆成两件事：
        #        · 写库并打 blocked=1：消息流照常出现，前端渲染成灰扑扑的
        #          「已拉黑 · 未处理」，一眼区分「没处理」和「没收到」
        #        · 只发 message.blocked，**不发 message.received**：订阅总线的插件
        #          （ai_reply 等）收不到，AI 不会回黑名单用户；命令也不匹配
        #      首次命中仍回一条被动提醒（已提醒状态持久化，重启不重复）。
        if self.blacklist is not None:
            blocked_id = self.blacklist.hit(event.user_openid, event.group_openid)
            if blocked_id:
                log.info("黑名单命中，仅入库不处理：id={} user={} event={}", blocked_id, event.user_openid, event.event_type)
                self._store_inbound(event, blocked=1)
                await self.bus.publish("message.blocked", replace(event, blocked=True))
                await self._notify_blacklisted(event, blocked_id)
                return DispatchResult(error=f"已拉黑：{blocked_id}")

        # a1. 判定本条是否 @ 了机器人，并算出「剥掉全部 @ 段」后的文本（2026-10-24
        #     契约：文本零 @，@ 到的人的信息只走 event.mentions，插件不解析文本）。
        #     写库（b 段）仍用原文；命令匹配（d/e1）用 body。
        #     已知毛边：总线（c 段）在消息「既不带配置前缀也不带 /」时发的
        #     仍是原文（含 @ 段）；带前缀（含 / 兜底）的消息发的是剥净文本。
        #
        #     两个产出的含义（后面 8 站全靠它们）：
        #       body   —— 剥完全部 @ 段的正文。例：'<@机器人ID> /签到 <@某人ID>'
        #                  → '/签到'。注意：命令前缀 '/' 还没剥，要到 c/d 段才剥
        #       at_bot —— 这条消息 @ 了机器人吗（开头或句中 @ 都算；<@all> 不算）。
        #                  '@张三 /menu' 这种 @ 的是真人 → at_bot=False，
        #                  落进 d 段 _should_match_command 的 group_all 分支：
        #                  只开 group_at 的配置不响应命令，group_at 语义由分链保住
        body, at_bot = _strip_bot_mentions(event.content, event)
        # 平台在「官方 @ 消息」事件（GROUP_AT_MESSAGE_CREATE）里已替我们剥掉开头
        # @机器人 段——剥不到它，所以这种事件类型直接认定 at_bot=True
        #（中段的 @ 段仍会由 _strip_bot_mentions 删掉）
        if event.event_type == EVENT_GROUP_AT:
            at_bot = True
        # 把 at_bot 补回事件对象：总线订阅方（ai_reply 等）靠它判断「要不要理这条」
        event = replace(event, at_bot=at_bot)

        # a. 创建被动回复上下文（决定该 msg_id 的可用次数与有效期）
        #    QQ 规矩：机器人想回话，必须凭「触发消息的 id」，且一条消息最多回 4~5 条。
        #    这里就是给这条消息「发额度」。后面任何插件调 ctx.reply 都在花这个额度。
        self.reply_manager.create_context(event.msg_id, event.event_type, event.message_scene)

        # b. 写入 messages 表（历史回填数据源；DB 未初始化/写库失败不影响分发）
        #    注意存的是 event.content = 平台原文（带 @ 段）——消息流显示用户原话。
        self._store_inbound(event)

        # c. 发布到总线（WebSocket 推送器订阅 message.received）。（AI 的路）
        #    消息以配置前缀（command_prefix，默认'/'）或兜底 '/' 开头时，
        #    剥掉前缀再传给插件；两者都不带时发原文。
        #    messages 表仍存原文（消息流要显示用户原话），命令匹配不受影响。
        #
        #    ── 逐行拆解（★ 这里是「重复」的第一处：prefix 在这算第 1 遍）──
        #    总线 = 一个「大喇叭」：谁订阅了 message.received，谁就能听到每条消息。
        #    ai_reply（鲸鱼 AI）不注册命令，它就是靠听这个喇叭干活的。

        bus_event = event
        # 取配置里设定的命令前缀（机器人设定页那个「命令前缀」输入框）；没配置就是空'/'
        prefix = getattr(self.settings, "command_prefix", "/")

        # 消息真的以这个前缀开头 → 发到总线前把它剥掉，
        # 订阅插件听到的是 '/' 之后的文本。例：'/签到' → '签到'
        if prefix and body.startswith(prefix):
            bus_event = replace(event, content=body[len(prefix):].lstrip())
        elif self.settings.command_prefix != "/" and body.startswith("/"):
            # 「/ 兜底前缀」（0.3.11 契约，0.3.18 补全实现）：没配前缀（或配的
            # 不是 /）时，/ 开头的消息总线同样把斜杠剥掉——和命令路的 slash
            # 兜底同一语义，订阅插件听到的是 '/' 之后的文本。例：'/menu' → 'menu'
            bus_event = replace(event, content=body[1:].lstrip())

        # 真正广播。注意：消息既不带配置前缀也不带 / 时 bus_event == event，
        # 总线上是【原文】；messages 表仍存原文（消息流要显示用户原话）
        await self.bus.publish("message.received", bus_event)

        # d. 按规则判断是否尝试匹配命令（插件的路）
        #    走到这说明总线已经广播完了。总线（AI 的路）和命令匹配（插件的路）
        #    互不干扰：AI 爱答不答，不影响命令要不要执行，反之亦然。
        if self.plugin_manager is None or self.settings is None:
            return DispatchResult()
        # 该不该试命令匹配？规则在 _should_match_command（文件末尾）：
        #   配了前缀 → 永远试；
        #   没配前缀 → 看 no_prefix 配置（私聊开不开 / 群里 @ 开不开 / 群里全量开不开）
        if not self._should_match_command(event, at_bot):
            return DispatchResult()

        # 「/ 兜底前缀」：机器人设定没配前缀（no_prefix 模式）或配的不是 / 时，
        # 以 / 开头的消息仍按「/ 是命令前缀」再解析一次
        # 判据是「首词不是已注册命令」才重试，裸命令（不带 /）的匹配不受影响。
        #
        #    ── 逐行拆解（★ 这里是「重复」的第二处：parse 试错两次）──
        #    parse(文本, 前缀) 的行为：文本以前缀开头 → 返回 (命令名, 参数)；
        #    不以前缀开头 → 返回 None。命令名必须和注册表里的对上才算命中。
        slash_fallback = False
        # 第 1 次尝试：按【配置的前缀】解析。例：前缀='/'，'/签到' → ('签到', [])
        parsed = parse(body, self.settings.command_prefix)
        # 三个条件同时成立才重试：
        #   ① 第 1 次没解析出来，或解析出的命令名注册表里没有（试错失败）
        #   ② 消息以 / 开头
        #   ③ 配置的前缀不是 '/' 本身（否则重试也是白试）
        if (
            (parsed is None or self.plugin_manager.command_registry.find(parsed[0]) is None)
            and body.startswith("/")
            and self.settings.command_prefix != "/"
        ):
            # 第 2 次尝试：把 '/' 当前缀再解析一次。例：'/签到' → ('签到', [])
            cand = parse(body, "/")
            # 这次必须真命中注册表才采纳——防止把 '/乱打的' 误当成命令
            if cand is not None and self.plugin_manager.command_registry.find(cand[0]) is not None:
                parsed = cand
                # 留个标记给 e1：命中的命令是靠 '/' 兜底解析的（e1 剥斜杠要用）
                slash_fallback = True
        # 两次都解析不出来 → 不是命令，结束（总线已经广播过了，AI 该答的会答）
        if parsed is None:
            return DispatchResult()
        name, args = parsed

        # 按命令名查注册表（所有插件启动时把自己注册的命令都登记在这）
        cmd = self.plugin_manager.command_registry.find(name)
        if cmd is None:
            # 没这个命令。只有 debug 级日志——所以真机上「/乱打的」没反应时
            # INFO 日志里什么都看不到（这是历史行为，要不要升级成 INFO 等拍板）
            log.debug("未匹配的命令：{}", name)
            return DispatchResult()
        # 命令存在但它的插件被停用了 → 也不执行
        if not self.plugin_manager.is_enabled(cmd.plugin_name):
            log.info("插件已禁用，跳过命令：plugin={} command={}", cmd.plugin_name, name)
            return DispatchResult(error=f"插件已禁用：{cmd.plugin_name}")

        # e. 构造插件上下文
        #    ctx = 塞给插件命令处理函数的「全套工具包」，包括：
        #    看到的消息文本、平台原文、命令参数、插件自己的配置、回复方法 reply()。
        plugin = self.plugin_manager.plugins.get(cmd.plugin_name)
        declared = getattr(plugin, "permissions", []) if plugin else []
        # e1. 命中命令后，插件看到的是「无任何 @ 段、无前缀」的命令体（保留命令名）。
        #     @ 段在 a1 已全部剥掉（2026-10-24 契约），这里只剩前缀要剥。
        #     未命中命令的消息走不到这里，也就不会创建副本。
        #
        #    ── 逐行拆解（★ 这里是「重复」的第三处：再剥一次前缀）──
        #    c 段给总线剥过一遍前缀，这里给命令插件再剥一遍——剥的是同一个前缀，
        #    但因为总线事件和命令体是两条路，各剥各的，代码就长成了两份。
        prefix = self.settings.command_prefix
        command_body = body.strip()
        # 情形一：按配置前缀命中的（前缀='/'，消息='/签到'）→ 剥掉 '/'
        if prefix and command_body.startswith(prefix):
            command_body = command_body[len(prefix):].lstrip()
        elif slash_fallback and command_body.startswith("/"):
            # 情形二：经 d 段「/ 兜底」命中的 → 同样把斜杠剥掉，插件看到的才是纯命令体
            command_body = command_body[1:].lstrip()
        # 两种情形殊途同归：插件 ctx 里看到的都是 '签到'（不带 @、不带 /）
        ctx = PluginContext(
            event=replace(event, content=command_body),
            framework=self.framework,
            plugin_name=cmd.plugin_name,
            declared_permissions=declared,
        )
        # PluginContext.__init__ 用 event.content 填 raw_content，而上面传进去的
        # event 已是命令体 —— 补回原文，否则插件再也拿不到平台原文。
        # （所以插件里有三个东西：ctx.event.content=命令体、ctx.raw_content=原文、
        #   ctx.args=参数拆好的列表）
        ctx.raw_content = event.content
        ctx.args = args
        # 注入插件配置（toml 默认值 + KV 覆盖，由 PluginManager 合并）
        ctx.config = plugin.config if plugin is not None else {}

        # f. 权限检查：不足时回复提示（回复失败静默，避免二次异常）
        if not permission.check(event.user_openid, cmd.permission, self.settings):
            log.warning(
                "命令权限不足：user={} command={} 需要 {}",
                event.user_openid, name, cmd.permission,
            )
            try:
                await ctx.reply("权限不足，无法执行该命令")
            except Exception:
                log.debug("权限不足提示回复失败", exc_info=True)
            return DispatchResult(error="权限不足")

        # f1. 命令使用统计：权限检查通过之后、调用 handler 之前才计数
        #     （权限被拒 / 插件禁用的不进账；写库失败只告警，绝不让记账失败影响命令执行）
        try:
            _record_command_use(cmd.plugin_name, cmd.name)
        except Exception:
            log.warning(
                "命令使用统计写库失败：plugin={} command={}", cmd.plugin_name, name, exc_info=True
            )

        # g. 执行命令处理器：插件异常仅记录，不崩溃主流程
        try:
            await cmd.handler(ctx)
        except Exception as e:
            log.exception("插件命令执行异常：plugin={} command={}", cmd.plugin_name, name)
            await publish_notify(self.bus, "plugin_error", "插件执行异常", f"{cmd.plugin_name}/{name}: {e!r}")
            return DispatchResult(matched=cmd.name, sent=False, error=str(e))
        return DispatchResult(matched=cmd.name, sent=True)

    def _store_inbound(self, event: MessageEvent, *, blocked: int = 0) -> None:
        """把收到的消息写进 messages 表（消息流 / 历史检索的唯一数据源）。

        blocked=1 表示命中黑名单：这条**只入库备查**，调用方必须跳过总线与
        命令匹配。写库失败只警告不中断——聊天机器人不该因为数据库挂了就
        连消息都不分发（这条红线 0.3.9 起就没变过）。
        """
        try:
            from qqbot.storage import models as storage_models
            from qqbot.storage.db import get_session

            with get_session() as session:
                session.add(storage_models.Message(
                    msg_id=event.msg_id,
                    event_type=event.event_type,
                    user_openid=event.user_openid,
                    group_openid=event.group_openid,
                    content=event.content,
                    message_type=event.message_type,
                    # 附件落 JSON：图片/文件类消息的 content 往往是空串，
                    # 不存附件这一行在消息流里就只剩一个空气泡（见 models.Message.media）
                    media=dump_media(event.media),
                    # 作者信息落 JSON（0.3.28 起）：昵称/头像给消息流展示用；
                    # 入站消息都有，出站行由 sender._record_sent 显式写 None。
                    author=dump_author(event.author),
                    direction="in",
                    timestamp=event.timestamp,
                    blocked=blocked,
                ))
                session.commit()
        except Exception:
            log.warning("消息写库失败（不影响分发）", exc_info=True)

    async def _notify_blacklisted(self, event: MessageEvent, blocked_id: str) -> None:
        """黑名单首次命中的被动提醒：只发一次（状态在 Blacklist 里持久化）。

        提醒本身就是一条被动回复，所以这里要为该 msg_id 建回复上下文；
        发送失败只记日志——黑名单消息的主流程是「忽略」，提醒失败不能改变这一点。
        """
        if not self.blacklist.consume_notify(blocked_id):
            return
        text = (
            "本群已被拉黑，小梦不再处理本群的消息。"
            if blocked_id == event.group_openid
            else "你已被拉黑，小梦不再处理你的消息。"
        )
        self.reply_manager.create_context(event.msg_id, event.event_type, event.message_scene)
        sender = getattr(self.framework, "sender", None)
        if sender is None:
            log.warning("黑名单提醒未发送（sender 未就绪）：id={}", blocked_id)
            return
        try:
            await sender.reply(event, text)
            log.info("黑名单首次提醒已发送：id={}", blocked_id)
        except Exception:
            log.warning("黑名单提醒发送失败（不重试）：id={}", blocked_id, exc_info=True)

    async def dispatch_event(self, event: Any) -> None:
        """分发**非消息事件**（群成员进出 / 机器人入退群 / 申请加群 / 好友变化 /
        主动消息送达状态 / 按钮互动）到插件事件钩子。

        与 `dispatch` 的区别：这类事件没有 msg_id，默认不能用 `ctx.reply()`。
        但**带 `event_id` 的事件可以**（官方「msg_id 与 event_id 二选一」）——
        所以这里也会为它们建立被动回复上下文（见下方 a2）。
        """
        # a. 发布到总线（与 message.received 同构，供后续推送/观察）
        await self.bus.publish("event.received", event)

        # a2. 事件型被动回复凭据：官方支持 INTERACTION_CREATE / GROUP_ADD_ROBOT /
        #     GROUP_MSG_RECEIVE（群）、INTERACTION_CREATE / C2C_MSG_RECEIVE /
        #     FRIEND_ADD（单聊）用 event_id 替代 msg_id 做被动回复 ——
        #     这条通道不吃主动消息频控，也不需要 active_message 权限。
        credential = reply_credential(event)
        if credential:
            self.reply_manager.create_context(credential, event.event_type, event_scene(event))

        # b. 分发给订阅了该事件的插件
        if self.plugin_manager is None:
            return
        for hook in self.plugin_manager.find_event_handlers(event.event_type):
            if not self.plugin_manager.is_enabled(hook.plugin_name):
                log.debug(
                    "插件已禁用，跳过事件：plugin={} event={}",
                    hook.plugin_name, event.event_type,
                )
                continue
            plugin = self.plugin_manager.plugins.get(hook.plugin_name)
            ctx = PluginContext(
                event=event,
                framework=self.framework,
                plugin_name=hook.plugin_name,
                declared_permissions=getattr(plugin, "permissions", []) if plugin else [],
            )
            ctx.config = plugin.config if plugin is not None else {}
            failed = False
            try:
                await hook.handler(ctx)
            except Exception as e:
                failed = True
                # 与命令一致：插件异常只记录 + 发通知，不影响其他订阅者
                log.exception(
                    "插件事件处理异常：plugin={} event={}", hook.plugin_name, event.event_type
                )
                await publish_notify(
                    self.bus, "plugin_error", "插件执行异常",
                    f"{hook.plugin_name}@{event.event_type}: {e!r}",
                )
            finally:
                await self._ensure_interaction_acked(ctx, event, failed=failed)

    async def _ensure_interaction_acked(self, ctx: PluginContext, event: Any, *, failed: bool) -> None:
        """按钮互动的**兜底回应**。

        官方原文：「收到事件后需调用 PUT /interactions/{interaction_id} 接口回应，
        **否则客户端会一直 loading 直到超时**」。插件忘了回应，用户看到的就是一个
        永远转圈的按钮 —— 这是「静默失败」的界面版。所以框架在 handler 返回后补一次，
        并记 warning 让插件作者能发现。

        兜底**不走权限门**（这是框架行为，不是插件的显式动作），无权限门实现见
        `PluginContext._respond_interaction`。
        """
        if getattr(event, "event_type", None) != EVENT_INTERACTION_CREATE:
            return
        if getattr(event, "interaction_type", None) not in _INTERACTION_ACK_TYPES:
            return
        if ctx.interaction_responded:
            return
        if not getattr(event, "event_id", None):
            return
        log.warning(
            "插件未回应互动事件，框架兜底回应：plugin={} type={} event_id={}",
            ctx.plugin_name, event.interaction_type, event.event_id,
        )
        try:
            await ctx._respond_interaction(1 if failed else 0)
        except Exception:
            # 兜底失败不能再抛：它已经在 plugin 异常处理的 finally 里
            log.exception("兜底回应互动事件失败：event_id={}", event.event_id)

    def _should_match_command(self, event: MessageEvent, at_bot: bool = False) -> bool:
        """根据 command_prefix 与 no_prefix 配置判断是否尝试匹配命令。

        at_bot：本条消息是否 @ 了机器人（由 dispatch 在剥离 @ 段时判定）。
        不能用 `event_type == GROUP_AT_MESSAGE_CREATE` 替代 —— 开了全量的群里，
        @机器人 只推 GROUP_MESSAGE_CREATE，那个判断永远为假，`no_prefix.group_at`
        就成了死配置。
        """
        prefix = self.settings.command_prefix
        # 有前缀：始终尝试匹配（parser 会过滤非前缀消息）
        if prefix:
            return True

        no_prefix = self.settings.no_prefix
        # 私聊
        if event.message_scene == "c2c":
            return no_prefix.private

        # 群聊：先看有没有 @ 机器人，再看「全量里不带 @ 的裸指令」
        if at_bot:
            return no_prefix.group_at
        if event.event_type in (EVENT_GROUP_AT, "GROUP_MESSAGE_CREATE"):
            return no_prefix.group_all
        return False
