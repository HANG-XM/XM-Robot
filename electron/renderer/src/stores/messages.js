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
import { loadOrder, saveOrder } from "../orderPref";

/**
 * 上限 1000 = 回填 500 + 实时 500。
 *
 * 不能仍是 500：回填刚好 500 条时，**第一条实时消息就会把回填窗口里最老的一条挤掉**。
 * 用户正在看「昨天那段」时，一条新消息进来就会让列表顶部少一条，而界面上没有任何提示。
 * 1000 条气泡渲染未实测，若真机上卡顿，回到 500 并把这条注释一起删掉。
 */
const MAX_MESSAGES = 1000;

/**
 * 自增 uid：每条消息进入 store 时盖上，作为气泡 v-for 的 key。
 *
 * 为什么不能直接用 msg_id 当 key：被动回复复用触发消息的 msg_id（平台靠
 * msg_seq 递增区分，msg_id 不变），真实库里 34% 的行 msg_id 重复——
 * 重复 key 会让 Vue 的 keyed diff 错配节点，新消息一到就成片搬移/重建
 * 气泡，高峰期（40+ 条/分钟）足以把主线程搅卡（0.3.11 真机卡死根因）。
 * uid 只在本进程生命周期内唯一即可：列表本身也随窗口重开重建。
 */
let uidSeq = 0;

function withUid(m) {
  return { ...m, uid: ++uidSeq };
}

export const useMessagesStore = defineStore("messages", {
  state: () => ({
    list: [],
    sceneFilter: "all", // all / c2c / group
    timeRange: null, // [起, 止] epoch 毫秒，来自 n-date-picker 的 datetimerange；null = 不限
    order: loadOrder("messages"), // asc：旧在前（聊天记录习惯）/ desc：新在前（重启后保持上次选择）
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
    /** 切换展示顺序：只改 displayed 的输出顺序（不动 list，见文件头红线），并记住选择。 */
    setOrder(value) {
      if (value !== "asc" && value !== "desc") return;
      this.order = value;
      saveOrder("messages", value);
    },
    add(event) {
      this.list.push(withUid(event));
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
      this.list = (data.messages || []).map(withUid);
    },
  },
});
