/**
 * 消息 store：经 /ws/events 实时追加 message.received（由 App.vue 常驻连接写入），
 * 支持场景过滤、时间范围过滤与正序 / 逆序展示。
 *
 * 红线：list 永远按时间**升序存储**。order 只影响 displayed 的输出顺序 ——
 * 一旦去反转 list 本身，MAX_MESSAGES 的 `splice(0, n)` 就从「砍最老的」
 * 变成「砍最新的」，而且不报任何错。
 */

import { defineStore } from "pinia";
import { get } from "../api/client";
import { inTimeRange, msgTimeToMs } from "../timeRange";

/**
 * 上限 1000 = 回填 500 + 实时 500。
 *
 * 不能仍是 500：回填刚好 500 条时，**第一条实时消息就会把回填窗口里最老的一条挤掉**。
 * 用户正在看「昨天那段」时，一条新消息进来就会让列表顶部少一条，而界面上没有任何提示。
 * 1000 条气泡渲染未实测，若真机上卡顿，回到 500 并把这条注释一起删掉。
 */
const MAX_MESSAGES = 1000;

export const useMessagesStore = defineStore("messages", {
  state: () => ({
    list: [],
    sceneFilter: "all", // all / c2c / group
    timeRange: null, // [起, 止] epoch 毫秒，来自 n-date-picker 的 datetimerange；null = 不限
    order: "asc", // asc：旧在前（聊天记录习惯）/ desc：新在前
  }),
  getters: {
    filtered(state) {
      return state.list.filter((m) => {
        if (state.sceneFilter !== "all" && m.message_scene !== state.sceneFilter) return false;
        return inTimeRange(msgTimeToMs(m.timestamp), state.timeRange);
      });
    },
    /** 实际渲染顺序。只在这里反转，不动 list。 */
    displayed() {
      const rows = this.filtered;
      return this.order === "desc" ? rows.slice().reverse() : rows;
    },
  },
  actions: {
    add(event) {
      this.list.push(event);
      if (this.list.length > MAX_MESSAGES) {
        this.list.splice(0, this.list.length - MAX_MESSAGES);
      }
    },
    /** App.vue 常驻 events WS 收到消息时调用。 */
    addFromWs(data) {
      this.add(data);
    },
    /**
     * 历史回填：拉取最近 limit 条（timestamp 升序），替换现有列表。
     *
     * 默认 500 而不是 100：真实的 604 条样本里，**最近 100 条只覆盖 0.7 小时**，
     * 500 条覆盖 19 小时。时间筛选如果只拿 100 条，几乎必然筛出空白 ——
     * 功能看着有、实际用不上。500 同时是后端 `/api/messages/recent` 的上限。
     */
    async fetchRecent(limit = 500) {
      const data = await get(`/api/messages/recent?limit=${limit}`);
      this.list = data.messages || [];
    },
  },
});
