/**
 * HTTP 客户端：等核心就绪后初始化 axios，自动携带 Bearer Token。
 * 严禁在 core-ready 之前发请求；严禁硬编码端口/token。
 */

import axios from "axios";

let core = null; // { port, token }
let http = null;
let readyPromise = null;
let readyResolver = null; // 当前 initClient 等待的 resolver
let offReady = null; // onCoreReady 监听器 off 句柄（模块级只注册一次，防累积）

/** 等待核心握手的上限。略长于主进程 30 秒握手超时：先让主进程给出结论。 */
const INIT_TIMEOUT_MS = 35_000;

/** 常驻 core-ready 监听：setup 并 resolve 当前等待中的 initClient。 */
function ensureReadyListener() {
  if (offReady) return;
  offReady = window.qqbot.onCoreReady((info) => {
    setup(info);
    if (readyResolver) {
      const resolve = readyResolver;
      readyResolver = null;
      resolve(info);
    }
  });
}

/**
 * 等待核心握手（preload 暴露的 getCoreInfo/onCoreReady）。
 *
 * 超时是必需的：核心若从未输出握手行（缺依赖 / 被杀软拦截 / 崩在 import 阶段），
 * `core-ready` 永远不会广播，这个 Promise 会**永久 pending** —— 而 `App.vue` 的
 * `onMounted` 首行就 `await bot.init()`，于是后面全部不执行，界面停在「空数据、零提示」。
 * 超时后把 `readyPromise` 置空，下次调用重新等待：核心后来起来仍能自愈。
 *
 * @param timeoutMs 仅用于测试注入；生产走 INIT_TIMEOUT_MS。
 */
export function initClient(timeoutMs = INIT_TIMEOUT_MS) {
  if (readyPromise) return readyPromise;
  ensureReadyListener();
  readyPromise = new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      readyResolver = null;
      readyPromise = null; // 允许重试：下次调用重新等待
      reject(new Error(`等待核心就绪超时（${Math.round(timeoutMs / 1000)} 秒）`));
    }, timeoutMs);
    // 渲染进程可能晚于核心启动：先尝试直接拿
    Promise.resolve(window.qqbot.getCoreInfo()).then((cached) => {
      if (settled) return;
      if (cached) {
        settled = true;
        clearTimeout(timer);
        setup(cached);
        resolve(cached);
        return;
      }
      readyResolver = (info) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve(info);
      };
    });
  });
  // ensure() 等调用点不一定 catch：抑制 unhandled rejection 噪声。
  // 注意返回给调用方的仍是同一个 promise，await 依然会拿到 rejection。
  readyPromise.catch(() => {});
  return readyPromise;
}

function setup(info) {
  core = info;
  http = axios.create({
    baseURL: `http://127.0.0.1:${core.port}`,
    timeout: 15000,
  });
  // 请求拦截器：自动加 Authorization
  http.interceptors.request.use((config) => {
    config.headers.Authorization = `Bearer ${core.token}`;
    return config;
  });
}

export function getCore() {
  return core;
}

/** 核心重启后重置（主进程广播 core-exit 时调用）。
 *  onCoreReady 监听器保持常驻，不重复注册（防监听器累积）。 */
export function resetClient() {
  core = null;
  http = null;
  readyPromise = null;
  readyResolver = null;
}

async function ensure() {
  if (!http) await initClient();
  return http;
}

export async function get(url, config) {
  return (await (await ensure()).get(url, config)).data;
}

export async function post(url, data, config) {
  return (await (await ensure()).post(url, data, config)).data;
}

export async function put(url, data, config) {
  return (await (await ensure()).put(url, data, config)).data;
}

export async function del(url, config) {
  return (await (await ensure()).delete(url, config)).data;
}

/**
 * 下载文件（blob）：带 Content-Disposition 文件名解析，拿不到就用 fallbackName。
 * 供 CSV 导出等接口使用 —— 走 get 会把响应当 JSON 解析，二进制必须单独走这里。
 */
export async function download(url, fallbackName) {
  const http = await ensure();
  const res = await http.get(url, { responseType: "blob" });
  let name = fallbackName;
  const cd = res.headers["content-disposition"] || "";
  const m = cd.match(/filename="?([^";]+)"?/);
  if (m) name = decodeURIComponent(m[1]);
  const objectUrl = URL.createObjectURL(res.data);
  const a = document.createElement("a");
  a.href = objectUrl;
  a.download = name;
  a.click();
  URL.revokeObjectURL(objectUrl);
}
