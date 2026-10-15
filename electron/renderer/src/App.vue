<script setup>
import { computed, onMounted, onUnmounted, ref } from "vue";
import { darkTheme, NConfigProvider, NDialogProvider, NLayout, NLayoutSider, NLayoutContent, NMessageProvider } from "naive-ui";
import NotifyBridge from "./components/NotifyBridge.vue";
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
import { connectWs } from "./api/ws";
import { useBotStore } from "./stores/bot";
import { useMessagesStore } from "./stores/messages";
import { useLogsStore } from "./stores/logs";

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
const messagesStore = useMessagesStore();
const logsStore = useLogsStore();

// 应用级常驻 WebSocket：/ws/events 与 /ws/logs 随 App 生命周期存在，
// 页面切换不断开（消息/日志由 store 供所有页面消费，离开页面不再丢失）
let eventsConn = null;
let logsConn = null;

onMounted(async () => {
  await bot.init();
  // 先回填历史再连 WS：增量与回填不交错
  try {
    await messagesStore.fetchRecent(100);
  } catch {
    // 核心暂不可达或无历史：跳过回填
  }
  eventsConn = connectWs("/ws/events", (msg) => {
    if (msg.type === "message.received") messagesStore.addFromWs(msg.data);
    if (msg.type === "notify") window.qqbot.sendNotify(msg.data);
  });
  logsConn = connectWs("/ws/logs", (msg) => {
    if (msg.type === "log.record") logsStore.add(msg.data);
  });
  // 核心退出时日志序号空间随之重置，前端必须同步归零，
  // 否则新核心的日志（seq 从 1 重新开始）会被去重逻辑整体丢弃
  window.qqbot.onCoreExit(() => {
    logsStore.resetSeq();
  });
  // 首次运行引导：核心侧无配置文件时强制进入引导页
  try {
    const cfg = await get("/api/config");
    if (!cfg.config_exists) currentPage.value = "setup";
  } catch {
    // 核心暂不可达：保持默认页
  }
});

onUnmounted(() => {
  eventsConn?.close();
  logsConn?.close();
});
</script>

<template>
  <n-config-provider :theme="theme">
    <n-message-provider>
      <NotifyBridge />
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
