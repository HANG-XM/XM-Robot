/**
 * Bot 状态 store：核心就绪状态、在线状态、仪表盘统计（轮询 /api/stats）。
 */

import { defineStore } from "pinia";
import { get, initClient, resetClient } from "../api/client";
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
    /** 初始化：等核心就绪后开始轮询统计；核心重启后重建连接并恢复。 */
    async init() {
      await initClient();
      this.coreReady = true;
      await this.fetchStats();
      this._timer = setInterval(() => this.fetchStats(), 5000);

      // 核心重启/崩溃恢复后：重建 axios、清空旧数据、回填历史、恢复统计轮询。
      // onCoreReady 只在 init 时注册一次；WS 重连由 ws.js 的 core-ready 监听统一触发。
      window.qqbot.onCoreReady(async () => {
        resetClient();
        await initClient();
        this.coreReady = true;
        useMessagesStore().list = [];
        useLogsStore().list = [];
        try {
          await useMessagesStore().fetchRecent(100);
        } catch {
          // 回填失败不阻塞恢复
        }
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
