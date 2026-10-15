/**
 * 消息 store：经 /ws/events 实时追加 message.received（由 App.vue 常驻连接写入），
 * 支持场景过滤与历史回填（/api/messages/recent）。
 */

import { defineStore } from "pinia";
import { get } from "../api/client";

const MAX_MESSAGES = 500;

export const useMessagesStore = defineStore("messages", {
  state: () => ({
    list: [],
    sceneFilter: "all", // all / c2c / group
  }),
  getters: {
    filtered(state) {
      if (state.sceneFilter === "all") return state.list;
      return state.list.filter((m) => m.message_scene === state.sceneFilter);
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
    /** 历史回填：拉取最近 limit 条（timestamp 升序），替换现有列表。 */
    async fetchRecent(limit = 100) {
      const data = await get(`/api/messages/recent?limit=${limit}`);
      this.list = data.messages || [];
    },
  },
});
