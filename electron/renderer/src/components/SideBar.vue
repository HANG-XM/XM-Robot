<script setup>
import { computed } from "vue";
import { NMenu, NSpace, NTag, NSelect, NButton } from "naive-ui";
import { useBotStore } from "../stores/bot";

const props = defineProps({
  page: { type: String, required: true },
  themeMode: { type: String, default: "auto" },
});
const emit = defineEmits(["update:page", "set-theme"]);

const bot = useBotStore();

const menuOptions = [
  { label: "仪表盘", key: "dashboard" },
  { label: "消息流", key: "messages" },
  { label: "插件管理", key: "plugins" },
  { label: "日志", key: "logs" },
  { label: "主动消息", key: "active" },
  { label: "设置", key: "settings" },
];

const selected = computed({
  get: () => props.page,
  set: (v) => emit("update:page", v),
});

const themeOptions = [
  { label: "跟随系统", value: "auto" },
  { label: "深色", value: "dark" },
  { label: "浅色", value: "light" },
];

const minimize = () => window.qqbot.minimizeToTray();
</script>

<template>
  <div class="sidebar">
    <div class="brand">QQBot</div>
    <n-menu v-model:value="selected" :options="menuOptions" />
    <div class="bottom">
      <n-space vertical :size="8">
        <n-tag :type="bot.stats.bot_online ? 'success' : 'default'" size="small">
          {{ bot.stats.bot_online ? "Bot 在线" : "Bot 离线" }}
        </n-tag>
        <n-select
          :value="themeMode"
          :options="themeOptions"
          size="small"
          @update:value="(v) => emit('set-theme', v)"
        />
        <n-button size="small" secondary @click="minimize">最小化到托盘</n-button>
      </n-space>
    </div>
  </div>
</template>

<style scoped>
.sidebar {
  display: flex;
  flex-direction: column;
  height: 100%;
}
.brand {
  padding: 16px;
  font-size: 18px;
  font-weight: 600;
}
.bottom {
  margin-top: auto;
  padding: 12px 16px;
}
</style>
