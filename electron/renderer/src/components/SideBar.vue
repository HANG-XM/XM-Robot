<script setup>
import { computed } from "vue";
import AppIcon from "./AppIcon.vue";
import { useBotStore } from "../stores/bot";

const props = defineProps({
  page: { type: String, required: true },
  compact: { type: Boolean, default: false },
});
const emit = defineEmits(["update:page", "toggle-compact"]);
const bot = useBotStore();

const sections = [
  {
    label: "工作台",
    items: [
      { key: "dashboard", label: "仪表盘", icon: "dashboard" },
      { key: "messages", label: "消息流", icon: "messages" },
      { key: "active", label: "主动消息", icon: "active" },
    ],
  },
  {
    label: "管理",
    items: [
      { key: "plugins", label: "插件管理", icon: "plugins" },
      { key: "audit", label: "操作记录", icon: "audit" },
      { key: "logs", label: "运行日志", icon: "logs" },
    ],
  },
  {
    label: "系统",
    items: [
      { key: "settings", label: "设置", icon: "settings" },
      { key: "about", label: "关于", icon: "about" },
    ],
  },
];

const online = computed(() => !!bot.stats.bot_online);
const currentLabel = computed(() => {
  for (const section of sections) {
    const item = section.items.find((entry) => entry.key === props.page);
    if (item) return item.label;
  }
  return "初始设置";
});
</script>

<template>
  <aside class="sidebar" :class="{ compact }">
    <div class="brand">
      <div class="logo" aria-hidden="true">梦</div>
      <div v-if="!compact" class="brand-texts">
        <span class="name">小梦框架</span>
        <span class="brand-sub">QQ Bot Workspace</span>
      </div>
    </div>

    <nav class="sidebar-nav" aria-label="主导航">
      <div v-for="section in sections" :key="section.label" class="nav-section">
        <div v-if="!compact" class="nav-label">{{ section.label }}</div>
        <button
          v-for="item in section.items"
          :key="item.key"
          type="button"
          class="nav-item"
          :class="{ active: page === item.key }"
          :title="compact ? item.label : undefined"
          :aria-current="page === item.key ? 'page' : undefined"
          @click="emit('update:page', item.key)"
        >
          <AppIcon :name="item.icon" :size="19" />
          <span v-if="!compact" class="nav-text">{{ item.label }}</span>
          <i v-if="!compact && page === item.key" class="active-dot" />
        </button>
      </div>
    </nav>

    <div class="sidebar-footer">
      <div class="bot-status" :class="online ? 'online' : 'offline'" :title="currentLabel">
        <span class="status-dot" />
        <div v-if="!compact" class="status-copy">
          <strong>{{ online ? "机器人运行中" : "机器人离线" }}</strong>
          <span>{{ online ? "QQ 连接正常" : "等待核心连接" }}</span>
        </div>
      </div>
      <button
        type="button"
        class="collapse-button"
        :title="compact ? '展开侧栏' : '收起侧栏'"
        :aria-label="compact ? '展开侧栏' : '收起侧栏'"
        @click="emit('toggle-compact')"
      >
        <AppIcon name="chevron" :size="16" />
      </button>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  display: flex;
  height: 100%;
  flex-direction: column;
  padding: 22px 14px 14px;
}

.brand {
  display: flex;
  min-height: 42px;
  align-items: center;
  gap: 11px;
  padding: 0 8px;
  margin-bottom: 26px;
}

.logo {
  display: flex;
  width: 38px;
  height: 38px;
  flex: 0 0 38px;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  background: linear-gradient(145deg, var(--brand-hover), var(--brand));
  box-shadow: 0 7px 18px var(--brand-soft);
  color: #fff;
  font-size: 18px;
  font-weight: 700;
}

.brand-texts {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.name {
  color: var(--text-1);
  font-size: 15px;
  font-weight: 700;
  letter-spacing: 0.4px;
}

.brand-sub {
  overflow: hidden;
  color: var(--muted-2);
  font-size: 10px;
  letter-spacing: 0.35px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sidebar-nav {
  min-height: 0;
  flex: 1;
  overflow-x: hidden;
  overflow-y: auto;
  scrollbar-width: none;
}

.sidebar-nav::-webkit-scrollbar {
  display: none;
}

.nav-section + .nav-section {
  margin-top: 22px;
}

.nav-label {
  padding: 0 12px;
  margin-bottom: 7px;
  color: var(--muted-2);
  font-size: 10px;
  font-weight: 600;
  letter-spacing: 1.2px;
}

.nav-item {
  position: relative;
  display: flex;
  width: 100%;
  height: 42px;
  align-items: center;
  gap: 12px;
  padding: 0 12px;
  margin: 2px 0;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: var(--text-2);
  cursor: pointer;
  text-align: left;
  transition: color 150ms ease, background-color 150ms ease, transform 150ms ease;
}

.nav-item:hover {
  background: var(--surface-soft);
  color: var(--text-1);
}

.nav-item.active {
  background: var(--brand-soft);
  color: var(--brand);
  font-weight: 600;
}

.nav-item.active::before {
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: -14px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--brand);
  content: "";
}

.nav-text {
  overflow: hidden;
  flex: 1;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.active-dot {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 50%;
  background: currentColor;
}

.sidebar-footer {
  position: relative;
  display: flex;
  flex: none;
  flex-direction: column;
  gap: 8px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}

.bot-status {
  display: flex;
  min-height: 52px;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--border);
  border-radius: 11px;
  background: var(--surface);
  box-shadow: var(--shadow-1);
}

.status-dot {
  width: 8px;
  height: 8px;
  flex: 0 0 8px;
  border-radius: 50%;
  background: var(--muted-2);
}

.bot-status.online .status-dot {
  background: var(--success);
  box-shadow: 0 0 0 4px var(--success-soft);
}

.bot-status.offline .status-dot {
  background: var(--error);
  box-shadow: 0 0 0 4px var(--error-soft);
}

.status-copy {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.status-copy strong {
  overflow: hidden;
  color: var(--text-1);
  font-size: 11.5px;
  font-weight: 600;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.status-copy span {
  color: var(--muted);
  font-size: 10px;
}

.collapse-button {
  display: flex;
  height: 28px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--muted-2);
  cursor: pointer;
}

.collapse-button:hover {
  background: var(--surface-soft);
  color: var(--text-1);
}

.sidebar.compact {
  padding-right: 10px;
  padding-left: 10px;
}

.sidebar.compact .brand {
  justify-content: center;
  padding: 0;
}

.sidebar.compact .nav-item {
  justify-content: center;
  padding: 0;
}

.sidebar.compact .nav-item.active::before {
  left: -10px;
}

.sidebar.compact .bot-status {
  justify-content: center;
  padding: 8px 0;
}

.sidebar.compact .collapse-button svg {
  transform: rotate(180deg);
}
</style>
