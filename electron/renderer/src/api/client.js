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

/** 等待核心握手（preload 暴露的 getCoreInfo/onCoreReady）。 */
export function initClient() {
  if (readyPromise) return readyPromise;
  ensureReadyListener();
  readyPromise = new Promise(async (resolve) => {
    // 渲染进程可能晚于核心启动：先尝试直接拿
    const cached = await window.qqbot.getCoreInfo();
    if (cached) {
      setup(cached);
      resolve(cached);
      return;
    }
    readyResolver = resolve; // 等待下一次 core-ready 广播
  });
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
