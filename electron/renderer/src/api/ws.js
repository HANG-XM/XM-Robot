/**
 * WebSocket 封装：自动鉴权 + 指数退避自动重连（最长 30s）。
 */

import { getCore, initClient } from "./client";

const MAX_DELAY = 30000;

/**
 * @param {string} path 例如 /ws/events
 * @param {(msg: {type: string, data: any}) => void} onMessage
 * @returns {{ close: () => void }}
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

  return {
    close() {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    },
  };
}
