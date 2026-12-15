<script setup>
import { computed, defineAsyncComponent, onBeforeUnmount, onMounted, ref, watchEffect } from "vue";
import { darkTheme, NAlert, NButton, NConfigProvider, NDialogProvider, NLayout, NLayoutContent, NLayoutSider, NMessageProvider, NTooltip, dateZhCN, zhCN } from "naive-ui";
import NotifyBridge from "./components/NotifyBridge.vue";
import SideBar from "./components/SideBar.vue";
import AppIcon from "./components/AppIcon.vue";
import { get } from "./api/client";
import { connectWs } from "./api/ws";
import { cssVarsFor, overridesFor } from "./theme";
import { useBotStore } from "./stores/bot";
import { useMessagesStore } from "./stores/messages";
import { useLogsStore } from "./stores/logs";

// 页面按需加载：首屏只下载仪表盘，消息流、配置表单等不阻塞启动。
const pages = {
  dashboard: defineAsyncComponent(() => import("./pages/Dashboard.vue")),
  messages: defineAsyncComponent(() => import("./pages/Messages.vue")),
  audit: defineAsyncComponent(() => import("./pages/Audit.vue")),
  plugins: defineAsyncComponent(() => import("./pages/Plugins.vue")),
  logs: defineAsyncComponent(() => import("./pages/Logs.vue")),
  active: defineAsyncComponent(() => import("./pages/Active.vue")),
  settings: defineAsyncComponent(() => import("./pages/Settings.vue")),
  setup: defineAsyncComponent(() => import("./pages/Setup.vue")),
  about: defineAsyncComponent(() => import("./pages/About.vue")),
};

const pageMeta = {
  dashboard: { label: "仪表盘", hint: "运行概览" },
  messages: { label: "消息流", hint: "消息监控" },
  audit: { label: "操作记录", hint: "安全审计" },
  plugins: { label: "插件管理", hint: "扩展管理" },
  logs: { label: "运行日志", hint: "诊断与排错" },
  active: { label: "主动消息", hint: "消息触达" },
  settings: { label: "设置", hint: "框架配置" },
  setup: { label: "初始设置", hint: "快速开始" },
  about: { label: "关于", hint: "版本与诊断" },
};

const currentPage = ref("dashboard");
const currentMeta = computed(() => pageMeta[currentPage.value] || pageMeta.dashboard);
const compactSidebar = ref(false);
const manualExpanded = ref(false);
const narrow = ref(false);
const sidebarCompact = computed(() => (narrow.value ? !manualExpanded.value : compactSidebar.value));
function toggleSidebar() {
  if (narrow.value) manualExpanded.value = !manualExpanded.value;
  else compactSidebar.value = !compactSidebar.value;
}
const media = window.matchMedia("(max-width: 1080px)");
const syncNarrow = () => (narrow.value = media.matches);
media.addEventListener("change", syncNarrow);
syncNarrow();

const themeMode = ref(localStorage.getItem("theme") || "auto");
const systemDark = ref(window.matchMedia("(prefers-color-scheme: dark)").matches);
const colorSchemeMedia = window.matchMedia("(prefers-color-scheme: dark)");
const onColorScheme = (event) => (systemDark.value = event.matches);
colorSchemeMedia.addEventListener("change", onColorScheme);
const isDark = computed(() => themeMode.value === "dark" || (themeMode.value === "auto" && systemDark.value));
const theme = computed(() => (isDark.value ? darkTheme : null));
const themeOverrides = computed(() => overridesFor(isDark.value));

watchEffect(() => {
  const vars = cssVarsFor(isDark.value);
  document.documentElement.dataset.theme = isDark.value ? "dark" : "light";
  for (const [key, value] of Object.entries(vars)) document.documentElement.style.setProperty(key, value);
});

function setTheme(mode) {
  themeMode.value = mode;
  localStorage.setItem("theme", mode);
}

function cycleTheme() {
  setTheme(isDark.value ? "light" : "dark");
}

const themeLabel = computed(() => (isDark.value ? "切换到浅色模式" : "切换到深色模式"));
const coreError = ref("");
const coreErrorDetail = ref("");
const booting = ref(false);
let booted = false;
let eventsConn = null;
let logsConn = null;

const bot = useBotStore();
const messagesStore = useMessagesStore();
const logsStore = useLogsStore();
const coreStatus = computed(() => {
  if (coreError.value) return "offline";
  return bot.coreReady ? "online" : "offline";
});
const coreStatusText = computed(() => {
  if (coreError.value) return "核心未连接";
  return bot.coreReady ? "核心已连接" : "正在连接核心";
});

async function boot() {
  if (booting.value) return;
  booting.value = true;
  coreError.value = "";
  coreErrorDetail.value = "";
  try {
    await bot.init();
  } catch (error) {
    coreError.value = error?.message || String(error);
    coreErrorDetail.value = error?.response?.data?.detail || "";
    return;
  } finally {
    booting.value = false;
  }
  if (booted) return;
  booted = true;

  try {
    await messagesStore.fetchRecent();
  } catch {
    // 核心刚启动时历史库可能尚未就绪，WS 会继续接收增量。
  }
  eventsConn = connectWs("/ws/events", (msg) => {
    if (["message.received", "message.sent", "message.blocked"].includes(msg.type)) messagesStore.addFromWs(msg.data);
    if (msg.type === "notify") window.qqbot.sendNotify(msg.data);
  });
  logsConn = connectWs("/ws/logs", (msg) => {
    if (msg.type === "log.record") logsStore.add(msg.data);
  });
  window.qqbot.onCoreExit(() => logsStore.resetSeq());

  try {
    const cfg = await get("/api/config");
    if (!cfg.config_exists) currentPage.value = "setup";
  } catch {
    // 配置读取失败时保留当前页，错误由核心状态区统一提示。
  }
}

onMounted(boot);
onBeforeUnmount(() => {
  media.removeEventListener("change", syncNarrow);
  colorSchemeMedia.removeEventListener("change", onColorScheme);
  eventsConn?.close?.();
  logsConn?.close?.();
});
</script>

<template>
  <n-config-provider :theme="theme" :theme-overrides="themeOverrides" :locale="zhCN" :date-locale="dateZhCN">
    <n-message-provider>
      <NotifyBridge />
      <n-dialog-provider>
        <div class="app-frame" :class="{ narrow, 'sidebar-compact': sidebarCompact }">
          <div class="app-sidebar" :class="{ compact: sidebarCompact }">
            <SideBar
              v-model:page="currentPage"
              :compact="sidebarCompact"
              @toggle-compact="toggleSidebar"
            />
          </div>

          <n-layout class="app-main">
            <header class="app-topbar">
              <div class="topbar-context">
                <span>工作台</span>
                <AppIcon name="chevron" :size="13" />
                <strong>{{ currentMeta.label }}</strong>
                <span class="context-hint">{{ currentMeta.hint }}</span>
              </div>
              <div class="topbar-actions">
                <div class="core-pill" :class="coreStatus" role="status" aria-live="polite">
                  <span class="status-dot" />
                  <span>{{ coreStatusText }}</span>
                </div>
                <n-tooltip placement="bottom">
                  <template #trigger>
                    <button type="button" class="icon-button" :aria-label="themeLabel" :title="themeLabel" @click="cycleTheme">
                      <AppIcon :name="isDark ? 'sun' : 'moon'" :size="18" />
                    </button>
                  </template>
                  {{ themeLabel }}
                </n-tooltip>
              </div>
            </header>

            <n-layout-content class="app-content">
              <main class="page-shell">
                <n-alert v-if="coreError" type="error" title="暂时无法连接核心" class="page-notice core-error">
                  <div class="error-copy">{{ coreError }}</div>
                  <div v-if="coreErrorDetail" class="error-detail">{{ coreErrorDetail }}</div>
                  <div class="error-tip">请确认框架未被安全软件拦截，或到「关于」页打开数据目录查看 core 日志。</div>
                  <template #action>
                    <n-button size="small" :loading="booting" @click="boot">重新连接</n-button>
                  </template>
                </n-alert>

                <transition name="page" mode="out-in">
                  <component
                    :is="pages[currentPage]"
                    :key="currentPage"
                    :theme-mode="themeMode"
                    @set-theme="setTheme"
                    @navigate="currentPage = $event"
                    @setup-done="currentPage = 'dashboard'"
                  />
                </transition>
              </main>
            </n-layout-content>
          </n-layout>
        </div>
      </n-dialog-provider>
    </n-message-provider>
  </n-config-provider>
</template>

<style scoped>
.context-hint {
  padding-left: 10px;
  border-left: 1px solid var(--border);
  color: var(--muted-2);
}

.core-error {
  box-shadow: var(--shadow-1);
}

.error-copy {
  font-weight: 500;
}

.error-detail,
.error-tip {
  margin-top: 4px;
  color: var(--text-2);
  font-size: 12px;
}

/* 动态组件没有 Vue Router，这里用一个内联渲染入口保持页面切换动画。 */
:deep(.page-enter-active) {
  transition: opacity 150ms ease, transform 150ms ease;
}

:deep(.page-enter-from) {
  opacity: 0;
  transform: translateY(5px);
}

@media (max-width: 1080px) {
  .context-hint {
    display: none;
  }
}
</style>
