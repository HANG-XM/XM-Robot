/**
 * WebSocket 封装：自动鉴权 + 指数退避自动重连（最长 30s）。
 *
 * 所有活动连接登记在注册表中，核心重启后可经 reconnectAllWs() 立即重建，
 * 无需等待退避重试。
 */

import { getCore, initClient } from "./client";

const MAX_DELAY = 30000;

// 活动连接注册表（元素为连接的 handle）
const active = new Set();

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
    if (closed) return;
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
