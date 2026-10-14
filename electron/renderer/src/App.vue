<script setup>
import { computed, onMounted, ref } from "vue";
import { darkTheme, NConfigProvider, NDialogProvider, NLayout, NLayoutSider, NLayoutContent, NMessageProvider } from "naive-ui";
import SideBar from "./components/SideBar.vue";
import Dashboard from "./pages/Dashboard.vue";
import Messages from "./pages/Messages.vue";
import Plugins from "./pages/Plugins.vue";
import Logs from "./pages/Logs.vue";
import Active from "./pages/Active.vue";
import Settings from "./pages/Settings.vue";
import Setup from "./pages/Setup.vue";
import About from "./pages/About.vue";
import { get } from "./api/client";
import { useBotStore } from "./stores/bot";

const pages = { dashboard: Dashboard, messages: Messages, plugins: Plugins, logs: Logs, active: Active, settings: Settings, setup: Setup, about: About };
const currentPage = ref("dashboard");

// 主题：dark / light / auto（跟随系统），存 localStorage
const themeMode = ref(localStorage.getItem("theme") || "auto");
const systemDark = ref(window.matchMedia("(prefers-color-scheme: dark)").matches);
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", (e) => {
  systemDark.value = e.matches;
});
const theme = computed(() => {
  const dark = themeMode.value === "dark" || (themeMode.value === "auto" && systemDark.value);
  return dark ? darkTheme : null;
});
function setTheme(mode) {
  themeMode.value = mode;
  localStorage.setItem("theme", mode);
}

const bot = useBotStore();
onMounted(async () => {
  await bot.init();
  // 首次运行引导：核心侧无配置文件时强制进入引导页
  try {
    const cfg = await get("/api/config");
    if (!cfg.config_exists) currentPage.value = "setup";
  } catch {
    // 核心暂不可达：保持默认页
  }
});
</script>

<template>
  <n-config-provider :theme="theme">
    <n-message-provider>
      <n-dialog-provider>
        <n-layout has-sider style="height: 100vh">
          <n-layout-sider :width="220" bordered>
            <SideBar v-model:page="currentPage" />
          </n-layout-sider>
          <n-layout-content style="padding: 16px; overflow: auto">
            <component
              :is="pages[currentPage]"
              :theme-mode="themeMode"
              @set-theme="setTheme"
              @setup-done="currentPage = 'dashboard'"
            />
          </n-layout-content>
        </n-layout>
      </n-dialog-provider>
    </n-message-provider>
  </n-config-provider>
</template>
