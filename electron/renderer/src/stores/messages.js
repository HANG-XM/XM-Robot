/**
 * 消息 store：经 /ws/events 实时追加 message.received，支持场景过滤。
 */

import { defineStore } from "pinia";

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
  },
});
