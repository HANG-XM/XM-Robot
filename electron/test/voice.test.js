/**
 * 语音解码链路的测试（node --test electron/test）。
 *
 * 重点不是「能不能解码」，而是两件更容易悄悄坏掉的事：
 * 1. 白名单被绕过 —— 这是唯一的安全边界，URL 来自消息内容（外部输入）；
 * 2. 失败路径返回 { ok:false } 而不是抛异常 —— 抛出去就是一条消息渲染崩掉。
 *
 * 不联网、不依赖用户语音：SILK 夹具用 silk-wasm 自己 encode 出来再 decode 回来。
 */

const test = require("node:test");
const assert = require("node:assert");
const {
  createVoiceService,
  isAllowedVoiceUrl,
  pcmToWav,
  VOICE_SAMPLE_RATE,
} = require("../voice");
const { encode } = require("silk-wasm");

const GOOD_URL =
  "https://multimedia.nt.qq.com.cn/download?appid=1403&fileid=abc&rkey=def";

/** 造一段 0.5 秒 440Hz 的 pcm_s16le（用来喂 encode 生成 SILK 夹具）。 */
function makePcm(seconds = 0.5, sampleRate = VOICE_SAMPLE_RATE) {
  const n = Math.floor(seconds * sampleRate);
  const buf = new ArrayBuffer(n * 2);
  const view = new Int16Array(buf);
  for (let i = 0; i < n; i++) {
    view[i] = Math.round(Math.sin((2 * Math.PI * 440 * i) / sampleRate) * 8000);
  }
  return buf;
}

/** 最小 Response 替身：只实现 handle 里用到的部分。 */
function fakeResponse(bytes, { url = GOOD_URL, status = 200, headers = {} } = {}) {
  return {
    url,
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (k) => headers[String(k).toLowerCase()] ?? null },
    arrayBuffer: async () =>
      bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength),
  };
}

let silkFixture = null;
async function getSilkFixture() {
  if (!silkFixture) silkFixture = new Uint8Array((await encode(makePcm(), VOICE_SAMPLE_RATE)).data);
  return silkFixture;
}

// ---------- 白名单 ----------

test("白名单：三个 QQ 下载域 + https 才放行", () => {
  assert.strictEqual(isAllowedVoiceUrl(GOOD_URL), true);
  assert.strictEqual(isAllowedVoiceUrl("https://gzc-download.ftn.qq.com/ftn_handler/x?fname=a"), true);
  assert.strictEqual(isAllowedVoiceUrl("https://grouptalk.c2c.qq.com/qqdownload?filetype=1003"), true);
  // 主机名大小写不应成为绕过手段
  assert.strictEqual(isAllowedVoiceUrl("https://MULTIMEDIA.NT.QQ.COM.CN/download?x=1"), true);
});

test("白名单：后缀欺骗不能过", () => {
  // 这是白名单最常见的翻车点：用 endsWith 判域名就会被这条打穿
  assert.strictEqual(isAllowedVoiceUrl("https://multimedia.nt.qq.com.cn.evil.com/download"), false);
  assert.strictEqual(isAllowedVoiceUrl("https://evil.com/multimedia.nt.qq.com.cn"), false);
  assert.strictEqual(isAllowedVoiceUrl("https://evil.multimedia.nt.qq.com.cn/download"), false);
  // @ 前面那截是 userinfo，真正的主机是 evil.com
  assert.strictEqual(isAllowedVoiceUrl("https://multimedia.nt.qq.com.cn@evil.com/download"), false);
});

test("白名单：协议与畸形输入一律拒绝", () => {
  assert.strictEqual(isAllowedVoiceUrl("http://multimedia.nt.qq.com.cn/download"), false);
  assert.strictEqual(isAllowedVoiceUrl("file:///C:/Windows/win.ini"), false);
  assert.strictEqual(isAllowedVoiceUrl("javascript:alert(1)"), false);
  assert.strictEqual(isAllowedVoiceUrl(""), false);
  assert.strictEqual(isAllowedVoiceUrl(null), false);
  assert.strictEqual(isAllowedVoiceUrl(undefined), false);
  assert.strictEqual(isAllowedVoiceUrl(12345), false);
});

// ---------- WAV 封装 ----------

test("pcmToWav：头部字段与长度正确", () => {
  const pcm = new Uint8Array(3200); // 0.1 秒 @16k/mono/16bit
  const wav = pcmToWav(pcm, 16000);
  assert.strictEqual(wav.byteLength, 44 + 3200);
  assert.strictEqual(wav.toString("latin1", 0, 4), "RIFF");
  assert.strictEqual(wav.readUInt32LE(4), 36 + 3200);
  assert.strictEqual(wav.toString("latin1", 8, 12), "WAVE");
  assert.strictEqual(wav.toString("latin1", 12, 16), "fmt ");
  assert.strictEqual(wav.readUInt16LE(20), 1, "必须是 PCM");
  assert.strictEqual(wav.readUInt16LE(22), 1, "必须单声道");
  assert.strictEqual(wav.readUInt32LE(24), 16000, "采样率");
  assert.strictEqual(wav.readUInt32LE(28), 32000, "字节率");
  assert.strictEqual(wav.readUInt16LE(32), 2, "块对齐");
  assert.strictEqual(wav.readUInt16LE(34), 16, "位深");
  assert.strictEqual(wav.toString("latin1", 36, 40), "data");
  assert.strictEqual(wav.readUInt32LE(40), 3200);
});

// ---------- handle 正常路径 ----------

test("handle：解码成功并带缓存（第二次不再发请求）", async () => {
  const silk = await getSilkFixture();
  let calls = 0;
  const svc = createVoiceService({
    fetchImpl: async () => {
      calls += 1;
      return fakeResponse(silk);
    },
  });

  const first = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(first.ok, true, first.error);
  assert.ok(first.wav instanceof Uint8Array);
  assert.strictEqual(Buffer.from(first.wav).toString("latin1", 0, 4), "RIFF");
  assert.ok(first.durationMs > 0, "时长应为正数");
  assert.strictEqual(calls, 1);

  const second = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(second.ok, true);
  assert.strictEqual(calls, 1, "命中缓存不应再发请求");
  assert.strictEqual(second.durationMs, first.durationMs);
});

// ---------- handle 失败路径：一律 ok:false，绝不抛 ----------

test("handle：URL 不在白名单直接拒绝，连请求都不发", async () => {
  let calls = 0;
  const svc = createVoiceService({
    fetchImpl: async () => {
      calls += 1;
      return fakeResponse(new Uint8Array(1));
    },
  });
  const r = await svc.handle({ url: "https://evil.com/x.silk" });
  assert.strictEqual(r.ok, false);
  assert.strictEqual(calls, 0);
  assert.match(r.error, /不在允许范围/);
});

/** 302/303 重定向替身（Location 由调用方给）。 */
function redirectResponse(location, status = 302) {
  return {
    url: "",
    ok: false,
    status,
    headers: {
      get: (k) => (String(k).toLowerCase() === "location" ? location : null),
    },
    arrayBuffer: async () => new ArrayBuffer(0),
  };
}

/** 按顺序返回响应并记录每次请求的 url。 */
function queueFetch(responses) {
  let i = 0;
  const calls = [];
  const fn = async (url) => {
    calls.push(url);
    const r = responses[Math.min(i++, responses.length - 1)];
    return typeof r === "function" ? r(url) : r;
  };
  fn.calls = calls;
  return fn;
}

test("handle：重定向到非白名单域名要被拦住（每一跳都查）", async () => {
  const silk = await getSilkFixture();
  const fetchImpl = queueFetch([
    redirectResponse("https://evil.com/steal"),
    fakeResponse(silk), // 不该走到这里
  ]);
  const svc = createVoiceService({ fetchImpl });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /重定向/);
  assert.strictEqual(fetchImpl.calls.length, 1, "发现越界立刻停，不能先跟过去再检查");
});

test("handle：白名单内的重定向正常跟随", async () => {
  const silk = await getSilkFixture();
  const second = "https://gzc-download.ftn.qq.com/ftn_handler/abc?fname=v.silk";
  const fetchImpl = queueFetch([redirectResponse(second), fakeResponse(silk)]);
  const svc = createVoiceService({ fetchImpl });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, true, r.error);
  assert.strictEqual(fetchImpl.calls[1], second);
});

test("handle：相对 Location 要基于当前地址解析", async () => {
  const silk = await getSilkFixture();
  const fetchImpl = queueFetch([redirectResponse("/download?appid=1403&fileid=next"), fakeResponse(silk)]);
  const svc = createVoiceService({ fetchImpl });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, true, r.error);
  assert.strictEqual(
    fetchImpl.calls[1],
    "https://multimedia.nt.qq.com.cn/download?appid=1403&fileid=next"
  );
});

test("handle：重定向没有 Location / 跳数过多都要报错", async () => {
  const silk = await getSilkFixture();
  const noLoc = createVoiceService({
    fetchImpl: queueFetch([redirectResponse(null), fakeResponse(silk)]),
  });
  const r1 = await noLoc.handle({ url: GOOD_URL });
  assert.strictEqual(r1.ok, false);
  assert.match(r1.error, /Location/);

  // 永远 302 且每次都指向白名单内 → 必须有跳数上限，不能无限跟
  const loop = createVoiceService({
    fetchImpl: queueFetch([redirectResponse("https://multimedia.nt.qq.com.cn/download?loop=1")]),
  });
  const r2 = await loop.handle({ url: GOOD_URL });
  assert.strictEqual(r2.ok, false);
  assert.match(r2.error, /次数过多/);
});

test("handle：HTTP 404 老实报错", async () => {
  const svc = createVoiceService({ fetchImpl: async () => fakeResponse(new Uint8Array(4), { status: 404 }) });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /404/);
});

test("handle：非 SILK 内容不假装成功", async () => {
  const svc = createVoiceService({
    fetchImpl: async () => fakeResponse(new Uint8Array(64).fill(65)), // 一堆 'A'
  });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /SILK/);
});

test("handle：声明体积超限就拒绝（不下载）", async () => {
  const svc = createVoiceService({
    fetchImpl: async () => fakeResponse(new Uint8Array(16), { headers: { "content-length": "999999999" } }),
  });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /过大/);
});

test("handle：网络异常 / 超时也返回 ok:false", async () => {
  const svc = createVoiceService({
    fetchImpl: async () => {
      throw new Error("The operation was aborted");
    },
  });
  const r = await svc.handle({ url: GOOD_URL });
  assert.strictEqual(r.ok, false);
  assert.match(r.error, /aborted/);
});

test("handle：空 payload / 缺 url 不崩", async () => {
  const svc = createVoiceService({ fetchImpl: async () => fakeResponse(new Uint8Array(4)) });
  for (const payload of [null, undefined, {}, { url: "" }, { url: 42 }]) {
    const r = await svc.handle(payload);
    assert.strictEqual(r.ok, false, `payload=${JSON.stringify(payload)} 应失败`);
  }
});
