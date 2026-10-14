/**
 * Bot 状态 store：核心就绪状态、在线状态、仪表盘统计（轮询 /api/stats）。
 */

import { defineStore } from "pinia";
import { get, initClient, resetClient } from "../api/client";
import { reconnectAllWs } from "../api/ws";
import { useLogsStore } from "./logs";
import { useMessagesStore } from "./messages";

export const useBotStore = defineStore("bot", {
  state: () => ({
    coreReady: false,
    stats: {
      uptime: 0,
      bot_online: false,
      total_messages: 0,
      messages_per_minute: [],
      last_minute_messages: 0,
      today_active_messages: 0,
      active_quota_limit: 0,
      plugin_count: 0,
      config_load_failed: false,
    },
    _timer: null,
  }),
  actions: {
    /** 初始化：等核心就绪后开始轮询统计；核心退出时重置。 */
    async init() {
      await initClient();
      this.coreReady = true;
      await this.fetchStats();
      this._timer = setInterval(() => this.fetchStats(), 5000);

      // 核心重启/崩溃恢复后，重建连接、清空旧数据、恢复统计轮询
      window.qqbot.onCoreReady(async () => {
        resetClient();
        await initClient();
        this.coreReady = true;
        useMessagesStore().list = [];
        useLogsStore().list = [];
        reconnectAllWs();
        await this.fetchStats();
      });
    },
    async fetchStats() {
      try {
        this.stats = await get("/api/stats");
      } catch {
        // 核心暂时不可达：保持上次数据
      }
    },
  },
});
