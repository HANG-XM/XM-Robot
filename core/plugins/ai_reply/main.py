"""ai_reply 示例插件：@机器人即问，接 OpenAI 兼容接口（默认 DeepSeek）回答。

触发方式与其他示例插件不同——它不用 @on_command，而是在 on_load 里订阅消息总线：

    framework.bus.subscribe("message.received", handler)

这是因为「@机器人 但不带命令」的消息不会匹配任何命令，命令系统对它无能为力；
总线是插件拿到**任意消息**的唯一通道（文档 §9.4 的非正式通道）。

三条总线纪律（都是从坑里爬出来的，改这份代码前先读）：

1. 总线回调**没有 ctx**。回复要自己拿 event 调 ``framework.sender.reply(event, text)``。
2. 总线上发布的是**剥掉命令前缀后**的 content（框架契约 2026-10-23：
   `/签到` 到手是 `签到`；开头 @ 段仍要本插件自己剥，正则与框架 dispatcher
   的剥离规则保持一致）。首词是已注册命令就让路，未注册的兜底回答。
3. subscribe() 返回的取消订阅函数**必须**在 on_unload 调用，否则每次热重载
   都会多订阅一次，同一条消息被回答 N 遍。

错误出口：api_key 没配、超时、HTTP 非 200、未知异常，四种情况都会回复用户一句
人话，**绝不静默失败**（失败了连一条能告诉用户的路径都没有，是最坏的形态）。
"""

from __future__ import annotations

import asyncio
import re

import aiohttp

from qqbot.logging import get_logger
from qqbot.plugin import Plugin
from qqbot.storage import db as storage_db
from qqbot.storage.kv import KVStore

log = get_logger("plugin.ai_reply")

# 与 qqbot.framework.dispatcher._LEADING_MENTION 同规则：<@xxx> 记 1~64 个非空白字符。
# 框架只在「命令匹配」前剥 @ 段；总线发布的是原文，所以这里要自己剥一遍。
_LEADING_MENTION = re.compile(r"^(?:\s*<@[^>\s]{1,64}>\s*)+")


class AiReplyPlugin(Plugin):
    def __init__(self) -> None:
        super().__init__()
        self._unsub_message = None
        self._session: aiohttp.ClientSession | None = None
        # 会话记忆：key = group_openid or user_openid，value = [{"role","content"}, ...]
        # 只存内存，热重载/重启即清空 —— 示例插件不碰数据库。
        self._history: dict[str, list[dict]] = {}
        # 限制同时进行的 AI 请求数，防止群里连发消息把并发打爆
        self._semaphore = asyncio.Semaphore(3)
        # 会话配额计数（群按群、私聊按人；永久累计，存库）：与命令插件的
        # ctx.kv 同命名空间同源。总线回调没有 ctx，只能自建；
        # KVStore 构造不碰库，engine 由主程序 init_db。
        self._kv = KVStore("plugin:ai_reply", storage_db)

    # ---------- 生命周期 ----------

    async def on_load(self, framework) -> None:
        self._framework = framework
        self._unsub_message = None
        bus = getattr(framework, "bus", None)
        if bus is not None:
            self._unsub_message = bus.subscribe("message.received", self._on_message)
        log.info("ai_reply 已加载：@机器人 即可提问")

    async def on_unload(self) -> None:
        # 先解订阅（热重载必经此路），再关 HTTP 连接池
        if self._unsub_message is not None:
            self._unsub_message()
            self._unsub_message = None
        if self._session is not None:
            await self._session.close()
            self._session = None
        self._history.clear()
        log.info("ai_reply 已卸载")

    # ---------- 消息入口 ----------

    async def _on_message(self, event) -> None:
        # 1. 触发判定：@ 了本机机器人（任何场景），或私聊且开了 reply_private 开关
        #    （私聊没有 @ 段，at_bot 恒为 False；开关默认关，保持既有行为）
        at_bot = bool(getattr(event, "at_bot", False))
        if not at_bot:
            reply_private = bool(self.config.get("reply_private"))
            is_private = not getattr(event, "group_openid", None)
            if not (reply_private and is_private):
                return

        # 2. 剥掉开头的 @ 段（私聊消息没有 @ 段，剥完还是原文），剩下的问题为空就不接话
        question = _LEADING_MENTION.sub("", event.content or "").strip()
        if not question:
            return

        # 3. 命令前缀处理：不管插件怎么配，机器人设定（settings.command_prefix）
        #    里定义的命令前缀一律视为前缀，消息以它开头就自动剥掉。剥掉后：
        #    - 首词是**已注册命令** → 让路（命令系统会处理，AI 不抢也不复读）
        #    - 不是任何命令 → 兜底当普通问题回答（否则这类消息静默无出口）
        question = self._strip_command_prefix(question)
        if not question:
            return

        # 4. 没配 Key 就明说 —— 绝不静默吞掉
        api_key = str(self.config.get("api_key") or "").strip()
        if not api_key:
            await self._reply(event, "我还没配置 AI 的 api_key（插件配置里填），暂时答不了。")
            return

        answer = await self._ask(api_key, question, self._session_key(event))
        # 回答为空也算一种「失败要有出口」：宁可说一句，不让用户对着空气等
        await self._send_answer(event, answer or "AI 返回了空回答，再问一次试试。")

    # ---------- 回复 ----------

    # 被动回复上限：群 5 条 / 单聊 4 条（reply_manager.py 官方约束），留 1 条余量
    _MAX_SEGMENTS = 3

    async def _send_answer(self, event, answer: str) -> None:
        """把 AI 回答按**空行**拆成多条发送。

        AI 回答天然就有段落空行，无需角色卡配合；回答只有一段（无空行）时
        整条发，行为与单条回复完全一致。注意：切分点由 AI 的段落习惯决定，
        超出上限的段落合并进最后一条发出（前短后大是已知代价，用户拍板接受）。
        记忆里存的是**原始全文**（拆分只影响展示，不影响上下文）。
        中途某条被群配额拦下（_reply 返回 False）就停发剩余段落——
        告别语由 _reply 自己补，这里不重复发。
        """
        segments = [s.strip() for s in re.split(r"\n\s*\n+", answer) if s.strip()]
        if len(segments) <= 1:
            await self._reply(event, answer)
            return
        if len(segments) > self._MAX_SEGMENTS:
            head, tail = segments[: self._MAX_SEGMENTS - 1], segments[self._MAX_SEGMENTS - 1 :]
            segments = head + ["\n\n".join(tail)]
        for seg in segments:
            if not await self._reply(event, seg):
                break

    # ---------- 命令前缀 ----------

    def _strip_command_prefix(self, text: str) -> str:
        """命令让路判定：返回空串 = 让路，否则返回交给 AI 的问题文本。

        前缀来源（都不配置就等于无前缀，原文返回）：
        1. 机器人设定的 command_prefix（权威来源，框架命令系统同款）；
        2. 插件自己的 ignore_prefix（向后兼容，仅作补充）。

        **框架契约（2026-10-23）**：dispatcher 发布总线前已把命令前缀剥掉
        （`/签到` 到插件手里是 `签到`），所以这里对**收到的文本**（不管还有没有
        前缀残留）取首词查命令注册表（framework.plugin_manager.command_registry，
        与 dispatcher 的匹配同源，含别名、大小写不敏感）：
        - 已注册 → 返回空串（调用方直接忽略，让路给命令系统）；
        - 未注册 → 返回（剥掉残留前缀后的）问题，AI 兜底回答。
        注册表不可达时保守按「已注册」处理（不赌和命令系统双重复读）。
        """
        prefixes = self._command_prefixes()
        body = text
        for prefix in prefixes:
            if prefix and body.startswith(prefix):
                body = body[len(prefix):].lstrip()
                break
        if not body:
            return ""  # 光一个前缀（或框架剥完就空了），没内容
        first = body.split(None, 1)[0].lower()
        if self._is_registered_command(first):
            return ""
        return body

    def _command_prefixes(self) -> list[str]:
        prefixes: list[str] = []
        settings = getattr(self._framework, "settings", None)
        command_prefix = str(getattr(settings, "command_prefix", "") or "").strip()
        if command_prefix:
            prefixes.append(command_prefix)
        ignore_prefix = str(self.config.get("ignore_prefix") or "").strip()
        if ignore_prefix and ignore_prefix not in prefixes:
            prefixes.append(ignore_prefix)
        return prefixes

    def _is_registered_command(self, name: str) -> bool:
        pm = getattr(self._framework, "plugin_manager", None)
        registry = getattr(pm, "command_registry", None)
        if registry is None:
            return True  # 拿不到注册表 → 保守让路，避免和命令系统双重复读
        try:
            return registry.find(name) is not None
        except Exception:
            log.exception("查询命令注册表失败，按已注册命令让路处理")
            return True

    # ---------- 调用 AI ----------

    async def _ask(self, api_key: str, question: str, session_key: str) -> str:
        base_url = str(self.config.get("base_url") or "https://api.deepseek.com").rstrip("/")
        model = str(self.config.get("model") or "deepseek-chat")
        system_prompt = str(self.config.get("system_prompt") or "")
        try:
            timeout_seconds = float(self.config.get("timeout_seconds") or 30)
        except (TypeError, ValueError):
            timeout_seconds = 30.0
        try:
            max_history = int(self.config.get("max_history") or 0)
        except (TypeError, ValueError):
            max_history = 0

        messages: list[dict] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.extend(self._history.get(session_key, []))
        messages.append({"role": "user", "content": question})

        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        try:
            async with self._semaphore:
                async with self._session.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={"model": model, "messages": messages},
                    timeout=aiohttp.ClientTimeout(total=timeout_seconds),
                ) as resp:
                    if resp.status != 200:
                        detail = (await resp.text())[:200]
                        log.warning("AI 接口返回 {}: {}", resp.status, detail)
                        return f"AI 服务返回了 {resp.status}，暂时答不了。"
                    data = await resp.json()
        except asyncio.TimeoutError:
            log.warning("AI 请求超时（{}s）", timeout_seconds)
            return f"AI 想了 {timeout_seconds:.0f} 秒还没想出来，超时了，再问一次试试。"
        except aiohttp.ClientError as exc:
            log.warning("AI 请求失败：{}", exc)
            return "AI 网络请求失败，暂时答不了。"
        except Exception:
            log.exception("AI 请求出现未知异常")
            return "AI 出了点问题，暂时答不了。"

        try:
            answer = data["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, AttributeError, TypeError):
            log.warning("AI 响应结构不符合预期：{}", str(data)[:200])
            return "AI 返回的内容读不懂，暂时答不了。"

        self._remember(session_key, question, answer, max_history)
        return answer

    # ---------- 会话记忆 ----------

    @staticmethod
    def _session_key(event) -> str:
        # 群里按群共享上下文（群里大家和 AI 是同一场对话），单聊按人
        return getattr(event, "group_openid", None) or getattr(event, "user_openid", "") or ""

    def _remember(self, session_key: str, question: str, answer: str, max_history: int) -> None:
        if max_history <= 0 or not session_key:
            return
        history = self._history.setdefault(session_key, [])
        history.append({"role": "user", "content": question})
        history.append({"role": "assistant", "content": answer})
        # max_history 是「条数」上限（user+assistant 合计），保留最近的
        del history[:-max_history]

    # ---------- 回复 ----------

    async def _reply(self, event, text: str) -> bool:
        """总线回调里没有 ctx，直连 sender。用纯文本 reply，不赌 markdown 权限。

        会话配额（AIGC 限额场景）：群按群 openid、私聊按用户 openid 各自计数，
        插件发出的**每一条**消息（含分段、含错误提示）在**发送成功后**计数，
        达到 group_limit 就停发，并紧接着补发一次告别语
        （「发完第 N 条紧接着告别」，用户拍板）。
        计数永久存库，重启/热重载不清零；配额用尽后的所有触发静默忽略，
        不再调 AI 接口（省 token）。
        返回 False = 本条没有发出（配额拦下或发送失败），调用方应停止续发。
        """
        sid = str(
            getattr(event, "group_openid", None) or getattr(event, "user_openid", None) or ""
        )
        limit = self._group_limit()
        # 白名单会话（群/私聊均可）完全不受配额约束：不计数、不停发、无告别语
        counter = ""
        if sid and limit > 0 and sid not in self._whitelist():
            counter = f"session_sent:{sid}"
        if counter and int(self._kv.get(counter, 0) or 0) >= limit:
            # 额度已尽：告别语只在尚未成功发出过时补发一次，之后彻底安静
            await self._farewell(event, sid)
            return False
        try:
            sender = getattr(self._framework, "sender", None)
            if sender is None:
                log.error("framework.sender 不存在，无法回复 AI 结果")
                return False
            await sender.reply(event, text)
        except Exception:
            # 回复失败多半是被动回复额度耗尽 / msg_id 过期 —— 记日志，别把总线回调炸了
            log.exception("AI 回复发送失败：user={}", getattr(event, "user_openid", "?"))
            return False
        if counter:
            count = int(self._kv.get(counter, 0) or 0) + 1
            self._kv.set(counter, count)
            if count >= limit:
                await self._farewell(event, sid)
        return True

    def _group_limit(self) -> int:
        """每个会话（群 / 私聊用户）累计回复上限（条）；0 或配置非法 = 不限制。"""
        try:
            return int(self.config.get("group_limit") or 0)
        except (TypeError, ValueError):
            return 0

    def _whitelist(self) -> set[str]:
        """配额白名单（群 openid / 用户 openid 混填）；配置不是列表时视为空。"""
        raw = self.config.get("whitelist")
        if not isinstance(raw, list):
            return set()
        return {str(x).strip() for x in raw if str(x).strip()}

    async def _farewell(self, event, sid: str) -> None:
        """达到会话配额后的一次性告别语（群 / 私聊同一份文案）。

        「已发出」标记成功发出后才置位（存 KV，永久）——发送失败不置位，
        下次触发会重试；成功置位后对该会话**永不重发**。告别语本身不计入配额
        （它走 sender 直发，不经 _reply 的计数）。
        """
        flag = f"session_farewell:{sid}"
        if self._kv.get(flag, False):
            return
        text = str(self.config.get("group_limit_message") or "").strip()
        if not text:
            log.warning("会话 {} 已达配额上限，但未配置 group_limit_message，跳过告别语", sid)
            return
        try:
            sender = getattr(self._framework, "sender", None)
            if sender is None:
                log.error("framework.sender 不存在，无法发送会话配额告别语")
                return
            await sender.reply(event, text)
        except Exception:
            log.exception("会话配额告别语发送失败（下次触发会重试）：session={}", sid)
            return
        self._kv.set(flag, True)
        log.info("会话 {} 已达配额上限（{} 条），告别语已发出", sid, self._group_limit())
