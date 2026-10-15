/**
 * 核心重启后的连接重建：重置 axios、清空旧数据、重建全部 WebSocket。
 *
 * 用于：手动重启核心、崩溃自动重启后。
 * 注意：需在 core-ready 之后调用（initClient 会等待握手）。
 */

import { initClient, resetClient } from "./client";
import { reconnectAllWs } from "./ws";
import { useLogsStore } from "../stores/logs";
import { useMessagesStore } from "../stores/messages";

/**
 * 重建前端与核心的全部连接。
 * @returns {Promise<{port: number, token: string}>} 新的握手信息
 */
export async function reconnect() {
  // 1. 重置 axios（下次请求用新 port/token 重建实例）
  resetClient();
  // 2. 等待新握手（主进程已广播 core-ready 时立即返回缓存）
  const info = await initClient();
  // 3. 清空 stores 里的旧数据
  useMessagesStore().list = [];
  useLogsStore().list = [];
  // 4. 重建所有现有 WebSocket（/ws/events /ws/logs）
  reconnectAllWs();
  // 5. 历史回填（失败不阻塞重建）
  try {
    await useMessagesStore().fetchRecent(100);
  } catch {
    // 核心暂不可达：跳过
  }
  return info;
}
