/**
 * QQ 语音（SILK v3）→ WAV 的取回与解码。
 *
 * 为什么需要这一层：QQ 语音的真身是 SILK v3（扩展名伪装成 .amr），浏览器和
 * ffmpeg 都没有它的解码器，点开只会得到一片安静。silk-wasm 能把 SILK 解成
 * PCM，但它只能在 Node 环境跑 —— 渲染进程在打包后是 file://，加载不了 wasm。
 * 所以解码放在主进程。
 *
 * 三条硬约束（决定了它不是「本地转发」）：
 * 1. 不落盘 —— SILK 在内存里解完就丢，只有渲染进程拿到的那份 Blob 存活；
 * 2. 不开端口 —— 走既有 IPC，浏览器与本机其它程序都调不到；
 * 3. 只认三个 QQ 下载域 —— url 来自消息内容（外部输入），不校验就是 SSRF 跳板。
 *
 * fetch 由调用方注入（主进程传 Electron 的 net.fetch），这样测试可以塞一个
 * 假的 fetch 进来看白名单和错误分支，不必联网。
 */

const VOICE_HOSTS = new Set([
  "multimedia.nt.qq.com.cn",
  "gzc-download.ftn.qq.com",
  "grouptalk.c2c.qq.com",
]);

// 语音够用；实测解码器会自行重采样，给 8k/16k/24k/32k 的播放时长完全一致，不会变速变调
const VOICE_SAMPLE_RATE = 16000;
const VOICE_MAX_BYTES = 8 * 1024 * 1024; // 单条语音上限，防被喂进超大文件
const VOICE_TIMEOUT_MS = 20000;
const VOICE_CACHE_SIZE = 30; // 一条 3 秒语音约 100KB，30 条约 3MB

/**
 * 懒加载 silk-wasm：万一打包后 wasm 读不到，只让语音功能失效，
 * 不能连累整个应用起不来（顶部 require 抛错就是白屏 + 无核心）。
 */
let _silk = null;
function getSilk() {
  if (!_silk) _silk = require("silk-wasm");
  return _silk;
}

/** url 是否落在语音下载白名单内（必须 https + 主机名精确匹配）。 */
function isAllowedVoiceUrl(raw) {
  let u;
  try {
    u = new URL(String(raw));
  } catch {
    return false;
  }
  // 刻意用 hostname 精确匹配而不是 endsWith：`multimedia.nt.qq.com.cn.evil.com`
  // 这种后缀欺骗是白名单最常见的翻车点。
  return u.protocol === "https:" && VOICE_HOSTS.has(u.hostname.toLowerCase());
}

/** pcm_s16le 单声道 → WAV（44 字节头 + 数据）。 */
function pcmToWav(pcm, sampleRate) {
  const head = Buffer.alloc(44);
  head.write("RIFF", 0);
  head.writeUInt32LE(36 + pcm.byteLength, 4);
  head.write("WAVE", 8);
  head.write("fmt ", 12);
  head.writeUInt32LE(16, 16);
  head.writeUInt16LE(1, 20); // PCM
  head.writeUInt16LE(1, 22); // 单声道
  head.writeUInt32LE(sampleRate, 24);
  head.writeUInt32LE(sampleRate * 2, 28); // 字节率
  head.writeUInt16LE(2, 32); // 块对齐
  head.writeUInt16LE(16, 34); // 位深
  head.write("data", 36);
  head.writeUInt32LE(pcm.byteLength, 40);
  return Buffer.concat([head, Buffer.from(pcm)]);
}

/**
 * 建一个语音服务实例。
 * @param {{ fetchImpl: Function, timeoutMs?: number, maxBytes?: number }} opts
 */
function createVoiceService({ fetchImpl, timeoutMs = VOICE_TIMEOUT_MS, maxBytes = VOICE_MAX_BYTES } = {}) {
  if (typeof fetchImpl !== "function") throw new Error("createVoiceService 需要 fetchImpl");

  /**
   * 取回 SILK 字节。不落盘，全程在内存。
   *
   * 重定向必须自己走：Electron 的 net.fetch 不填 `res.url`（实测是空串），
   * 靠它复查「跳到哪儿了」等于没查。这里用 redirect:"manual"，每一跳的
   * Location 都过一遍白名单再跟，最多 3 跳。
   */
  async function fetchVoiceBytes(url) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      let current = url;
      for (let hop = 0; hop <= 3; hop++) {
        const res = await fetchImpl(current, { signal: ctrl.signal, redirect: "manual" });

        if (res.status >= 300 && res.status < 400) {
          const loc = res.headers.get("location");
          if (!loc) throw new Error(`语音地址重定向缺少 Location（HTTP ${res.status}）`);
          // 用当前地址做基准解析：Location 可能是相对路径
          const next = new URL(loc, current).href;
          if (!isAllowedVoiceUrl(next)) throw new Error("语音地址重定向到了非白名单域名");
          current = next;
          continue;
        }

        if (!res.ok) throw new Error(`下载语音失败（HTTP ${res.status}）`);
        const declared = Number(res.headers.get("content-length") || 0);
        if (declared > maxBytes) throw new Error("语音文件过大");
        const buf = new Uint8Array(await res.arrayBuffer());
        if (buf.byteLength === 0) throw new Error("语音内容为空");
        if (buf.byteLength > maxBytes) throw new Error("语音文件过大");
        return buf;
      }
      throw new Error("语音地址重定向次数过多");
    } finally {
      clearTimeout(timer);
    }
  }

  // 解码结果按 url 缓存：同一条语音反复点不该重复下载 + 解码
  const cache = new Map();

  /** IPC 入口：{ url } → { ok, wav: Uint8Array, durationMs } | { ok:false, error } */
  async function handle(payload) {
    const url = payload && typeof payload.url === "string" ? payload.url : "";
    if (!isAllowedVoiceUrl(url)) return { ok: false, error: "语音地址不在允许范围内" };

    const hit = cache.get(url);
    if (hit) return { ok: true, ...hit };

    try {
      const silk = await fetchVoiceBytes(url);
      const decoder = getSilk();
      // 个别客户端发的语音不带 SILK 机头，解不了就如实降级，不假装成功
      if (!decoder.isSilk(silk)) return { ok: false, error: "不是 SILK 语音，无法解码" };

      const { data, duration } = await decoder.decode(silk, VOICE_SAMPLE_RATE);
      if (!data || data.byteLength === 0) return { ok: false, error: "解码结果为空" };

      const result = { wav: new Uint8Array(pcmToWav(data, VOICE_SAMPLE_RATE)), durationMs: duration };
      if (cache.size >= VOICE_CACHE_SIZE) cache.delete(cache.keys().next().value);
      cache.set(url, result);
      return { ok: true, ...result };
    } catch (err) {
      return { ok: false, error: String((err && err.message) || err) };
    }
  }

  return { isAllowedVoiceUrl, fetchVoiceBytes, pcmToWav, handle, cache };
}

module.exports = {
  createVoiceService,
  isAllowedVoiceUrl,
  pcmToWav,
  VOICE_HOSTS,
  VOICE_SAMPLE_RATE,
  VOICE_MAX_BYTES,
  VOICE_TIMEOUT_MS,
};
