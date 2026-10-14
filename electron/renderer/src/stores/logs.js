/**
 * 日志 store：经 /ws/logs 实时追加，支持级别/关键字过滤与导出。
 */

import { defineStore } from "pinia";

const MAX_LOGS = 2000;

export const useLogsStore = defineStore("logs", {
  state: () => ({
    list: [],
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
      this.list.push(log);
      if (this.list.length > MAX_LOGS) {
        this.list.splice(0, this.list.length - MAX_LOGS);
      }
    },
    exportText() {
      return this.filtered
        .map((l) => `${l.time} | ${l.level} | ${l.name} | ${l.message}`)
        .join("\n");
    },
  },
});
