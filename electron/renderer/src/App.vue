<script setup>
import { computed, onMounted, ref, watchEffect } from "vue";
import { darkTheme, NAlert, NButton, NConfigProvider, NDialogProvider, NLayout, NLayoutSider, NLayoutContent, NMessageProvider, dateZhCN, zhCN } from "naive-ui";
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
import { cssVarsFor, overridesFor } from "./theme";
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
const isDark = computed(
  () => themeMode.value === "dark" || (themeMode.value === "auto" && systemDark.value)
);
const theme = computed(() => (isDark.value ? darkTheme : null));
const themeOverrides = computed(() => overridesFor(isDark.value));

// 把主色与语义色暴露成 CSS 变量：SVG 描边、自定义 scoped 样式无法读 naive-ui token
watchEffect(() => {
  const vars = cssVarsFor(isDark.value);
  for (const [k, v] of Object.entries(vars)) {
    document.documentElement.style.setProperty(k, v);
  }
});

function setTheme(mode) {
  themeMode.value = mode;
  localStorage.setItem("theme", mode);
}

// 核心未就绪时的错误文案；非空则界面顶部显示错误条
const coreError = ref("");
// WS 连接与首次引导判定只做一次（「重试」会再次调用 boot）
let booted = false;

const bot = useBotStore();
const messagesStore = useMessagesStore();
const logsStore = useLogsStore();

// 应用级常驻 WebSocket：/ws/events 与 /ws/logs 随 App 生命周期存在，
// 页面切换不断开（消息/日志由 store 供所有页面消费，离开页面不再丢失）
let eventsConn = null;
let logsConn = null;

/** 核心握手 + 首屏初始化。核心未就绪时置 coreError 并提前返回，由错误条上的「重试」再次调用。 */
async function boot() {
  coreError.value = "";
  try {
    await bot.init();
  } catch (e) {
    // 核心未就绪：不继续往下走 —— 连 WS 只会反复失败，界面也只会更乱
    coreError.value = e?.message || String(e);
    return;
  }
  if (booted) return; // WS 与首次引导判定只做一次
  booted = true;
  // 先回填历史再连 WS：增量与回填不交错
  try {
    await messagesStore.fetchRecent();
  } catch {
    // 核心暂不可达或无历史：跳过回填
  }
  eventsConn = connectWs("/ws/events", (msg) => {
    if (msg.type === "message.received" || msg.type === "message.sent") messagesStore.addFromWs(msg.data);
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
}

onMounted(boot);
</script>

<template>
  <n-config-provider :theme="theme" :theme-overrides="themeOverrides" :locale="zhCN" :date-locale="dateZhCN">
    <n-message-provider>
      <NotifyBridge />
      <n-dialog-provider>
        <n-layout has-sider style="height: 100vh">
          <n-layout-sider :width="228" :native-scrollbar="false">
            <SideBar v-model:page="currentPage" />
          </n-layout-sider>
          <n-layout-content content-style="padding: 20px 24px 32px" :native-scrollbar="false">
            <div class="page-shell">
              <n-alert v-if="coreError" type="error" title="核心未就绪" style="margin-bottom: 16px">
                {{ coreError }}。请检查托盘图标状态，或到「关于」页打开数据目录查看 core 日志。
                <template #action>
                  <n-button size="small" @click="boot">重试</n-button>
                </template>
              </n-alert>
              <component
                :is="pages[currentPage]"
                :theme-mode="themeMode"
                @set-theme="setTheme"
                @setup-done="currentPage = 'dashboard'"
              />
            </div>
          </n-layout-content>
        </n-layout>
      </n-dialog-provider>
    </n-message-provider>
  </n-config-provider>
</template>

<!-- 全局样式（非 scoped）：内容区骨架 + 按钮微交互，作用于整个应用 -->
<style>
/* 内容区统一骨架：最大宽度居中，小窗口自适应收缩（≥1024px 完整布局） */
.page-shell {
  max-width: 1320px;
  height: 100%;
  margin: 0 auto;
}

/* 按钮微交互：hover 轻浮 1px、active 回落，主按钮带主色柔光（§六-4） */
.n-button {
  transition:
    transform 0.18s var(--ease-out, ease-out),
    box-shadow 0.18s var(--ease-out, ease-out);
}
.n-button:not(.n-button--disabled):hover {
  transform: translateY(-1px);
}
.n-button:not(.n-button--disabled):active {
  transform: translateY(0);
}
.n-button.n-button--primary-type:not(.n-button--disabled):hover {
  box-shadow: var(--shadow-brand);
}
</style>
