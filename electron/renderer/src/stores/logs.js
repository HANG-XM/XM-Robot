/**
 * 日志 store：经 /ws/logs 实时追加，支持级别 / 关键字 / 时间范围过滤与正序、逆序展示。
 *
 * 红线：list 永远按到达顺序（升序）存储。order 只影响 displayed 的输出顺序 ——
 * 反转 list 本身会让 MAX_LOGS 的 `splice(0, n)` 变成「砍刚到的日志」。
 *
 * 另注意：日志记录里的 time 是**字符串** "YYYY-MM-DD HH:MM:SS"（到秒，无时区），
 * 不是 epoch。转换统一走 timeRange.js 的 logTimeToMs，别在这里另写一份。
 */

import { defineStore } from "pinia";
import { inTimeRange, logTimeToMs } from "../timeRange";
import { loadOrder, saveOrder } from "../orderPref";

const MAX_LOGS = 2000;
let uidSeq = 0;

export const useLogsStore = defineStore("logs", {
  state: () => ({
    list: [],
    lastSeq: 0, // 已收到的最大日志序号（服务端回填与增量重叠时按 seq 去重）
    levelFilter: "ALL",
    keyword: "",
    timeRange: null, // [起, 止] epoch 毫秒；null = 不限
    order: loadOrder("logs"), // asc：旧的在上（终端习惯）/ desc：新的在上（重启后保持上次选择）
  }),
  getters: {
    filtered(state) {
      const kw = state.keyword.trim().toLowerCase();
      return state.list.filter((item) => {
        if (state.levelFilter !== "ALL" && item.level !== state.levelFilter) return false;
        if (
          kw &&
          !item.message.toLowerCase().includes(kw) &&
          !item.name.toLowerCase().includes(kw)
        ) {
          return false;
        }
        return inTimeRange(logTimeToMs(item.time), state.timeRange);
      });
    },
    /** 实际渲染顺序。只在这里反转，不动 list。 */
    displayed() {
      const rows = this.filtered;
      return this.order === "desc" ? rows.slice().reverse() : rows;
    },
  },
  actions: {
    /** 切换展示顺序：只改 displayed 的输出顺序（不动 list，见文件头红线），并记住选择。 */
    setOrder(value) {
      if (value !== "asc" && value !== "desc") return;
      this.order = value;
      saveOrder("logs", value);
    },
    add(log) {
      if (log.seq != null && log.seq <= this.lastSeq) return; // 回填与增量重叠：丢弃旧序号
      if (log.seq != null) this.lastSeq = log.seq;
      this.list.push({ ...log, _uid: ++uidSeq });
      if (this.list.length > MAX_LOGS) {
        this.list.splice(0, this.list.length - MAX_LOGS);
      }
    },
    /** 核心重启：序号空间重置，必须同步归零，否则新核心的日志会被整体丢弃。 */
    resetSeq() {
      this.lastSeq = 0;
    },
    /**
     * 导出跟随**当前展示顺序**（所见即所导）。
     * 逆序时导出的文件也是新的在前 —— 这是有意的，不要让导出偷偷按正序写，
     * 否则用户会以为导出的和看到的是两份东西。
     */
    exportText() {
      return this.displayed
        .map((l) => `${l.time} | ${l.level} | ${l.name} | ${l.message}`)
        .join("\n");
    },
  },
});
