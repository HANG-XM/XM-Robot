/**
 * 日志 store：经 /ws/logs 实时追加，支持级别/关键字过滤与导出。
 */

import { defineStore } from "pinia";

const MAX_LOGS = 2000;

export const useLogsStore = defineStore("logs", {
  state: () => ({
    list: [],
    lastSeq: 0, // 已收到的最大日志序号（服务端回填与增量重叠时按 seq 去重）
    levelFilter: "ALL",
    keyword: "",
  }),
  getters: {
    filtered(state) {
      return state.list.filter((item) => {
        if (state.levelFilter !== "ALL" && item.level !== state.levelFilter) return false;
        if (state.keyword) {
          const kw = state.keyword.toLowerCase();
          return (
            item.message.toLowerCase().includes(kw) ||
            item.name.toLowerCase().includes(kw)
          );
        }
        return true;
      });
    },
  },
  actions: {
    add(log) {
      if (log.seq != null && log.seq <= this.lastSeq) return; // 回填与增量重叠：丢弃旧序号
      if (log.seq != null) this.lastSeq = log.seq;
      this.list.push(log);
      if (this.list.length > MAX_LOGS) {
        this.list.splice(0, this.list.length - MAX_LOGS);
      }
    },
    /** 核心重启：序号空间重置，必须同步归零，否则新核心的日志会被整体丢弃。 */
    resetSeq() {
      this.lastSeq = 0;
    },
    exportText() {
      return this.filtered
        .map((l) => `${l.time} | ${l.level} | ${l.name} | ${l.message}`)
        .join("\n");
    },
  },
});
