/**
 * WebSocket 封装：自动鉴权 + 指数退避自动重连（最长 30s）。
 *
 * 所有活动连接登记在注册表中，核心重启后可经 reconnectAllWs() 立即重建，
 * 无需等待退避重试。
 *
 * coreReady 标志：收到 core-exit 后暂停所有退避重连（核心重启窗口内
 * 旧端口不可达，重连必然失败）；收到 core-ready 后恢复并立即重建全部连接。
 */

import { getCore, initClient } from "./client";

const MAX_DELAY = 30000;

// 活动连接注册表（元素为连接的 handle）
const active = new Set();

// 核心就绪标志：core-exit → false（暂停重连），core-ready → true（立即重建）
let coreReady = true;

// 模块加载时注册一次 IPC 监听（preload 先于渲染进程执行，window.qqbot 必已存在）
if (window.qqbot?.onCoreExit && window.qqbot?.onCoreReady) {
  window.qqbot.onCoreExit(() => {
    coreReady = false;
  });
  window.qqbot.onCoreReady(() => {
    coreReady = true;
    // 同一 core-ready 事件还有 client.js 的监听器负责更新 port/token；
    // 延迟到本轮事件的所有监听器执行完再重建，避免用旧端口重连
    setTimeout(reconnectAllWs, 0);
  });
}

/**
 * @param {string} path 例如 /ws/events
 * @param {(msg: {type: string, data: any}) => void} onMessage
 * @returns {{ close: () => void, reconnect: () => void }}
 */
export function connectWs(path, onMessage) {
  let ws = null;
  let closed = false;
  let retries = 0;
  let timer = null;

  async function connect() {
    await initClient();
    // core-exit 前已排程的退避重连，到点时核心可能仍在重启窗口：跳过，
    // 等 core-ready 后由 reconnectAllWs 统一用新凭据重建
    if (closed || !coreReady) return;
    const { port, token } = getCore();
    ws = new WebSocket(`ws://127.0.0.1:${port}${path}?token=${encodeURIComponent(token)}`);

    ws.onopen = () => {
      retries = 0;
    };
    ws.onmessage = (e) => {
      try {
        onMessage(JSON.parse(e.data));
      } catch {
        // 忽略非 JSON 帧
      }
    };
    ws.onclose = () => {
      if (closed) return;
      if (!coreReady) return; // 核心重启窗口：暂停重连，等 core-ready 恢复
      const delay = Math.min(MAX_DELAY, 1000 * 2 ** retries++);
      timer = setTimeout(connect, delay);
    };
    ws.onerror = () => ws.close();
  }

  connect();

  const handle = {
    close() {
      closed = true;
      clearTimeout(timer);
      ws?.close();
      active.delete(handle);
    },
    /** 立即用最新的 port/token 重建连接（核心重启后调用）。 */
    reconnect() {
      if (closed) return;
      clearTimeout(timer);
      if (ws) {
        // 阻止旧连接触发退避重试
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
      }
      retries = 0;
      connect();
    },
  };
  active.add(handle);
  return handle;
}

/** 重建所有活动 WebSocket 连接（核心重启后调用）。 */
export function reconnectAllWs() {
  for (const handle of [...active]) handle.reconnect();
}
