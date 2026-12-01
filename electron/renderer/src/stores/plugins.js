/**
 * 插件 store：列表、启停、重载、配置读写。
 */

import { defineStore } from "pinia";
import { del, get, post, put } from "../api/client";

export const usePluginsStore = defineStore("plugins", {
  state: () => ({
    list: [],
    loading: false,
  }),
  actions: {
    async fetchAll() {
      this.loading = true;
      try {
        this.list = await get("/api/plugins");
      } finally {
        this.loading = false;
      }
    },
    async enable(name) {
      await post(`/api/plugins/${name}/enable`);
      await this.fetchAll();
    },
    async disable(name) {
      await post(`/api/plugins/${name}/disable`);
      await this.fetchAll();
    },
    async reload(name) {
      // 后端无论成败都返回 HTTP 200，业务成败在 body 的 ok 字段，需透传给页面判断
      const res = await post(`/api/plugins/${name}/reload`);
      await this.fetchAll();
      return res;
    },
    /**
     * 扫描插件目录，加载运行期间新放入的插件（无需重启框架）。
     * 返回 { ok, loaded: [名], failed: [目录名] }，幂等：重复点不重复加载。
     */
    async scanNew() {
      const res = await post("/api/plugins/scan");
      await this.fetchAll();
      return res;
    },
    async fetchConfig(name) {
      return await get(`/api/plugins/${name}/config`);
    },
    async saveConfig(name, config) {
      await put(`/api/plugins/${name}/config`, config);
    },
    /** 恢复默认：清掉 KV 里的差异覆盖，配置回退 plugin.toml 默认值。 */
    async resetConfig(name) {
      await del(`/api/plugins/${name}/config`);
    },
  },
});
