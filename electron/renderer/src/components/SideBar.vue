<script setup>
import { computed } from "vue";
import { NMenu, NSpace, NTag } from "naive-ui";
import { useBotStore } from "../stores/bot";

const props = defineProps({
  page: { type: String, required: true },
});
const emit = defineEmits(["update:page"]);

const bot = useBotStore();

const menuOptions = [
  { label: "仪表盘", key: "dashboard" },
  { label: "消息流", key: "messages" },
  { label: "插件管理", key: "plugins" },
  { label: "日志", key: "logs" },
  { label: "主动消息", key: "active" },
  { label: "设置", key: "settings" },
  { label: "关于", key: "about" },
];

const selected = computed({
  get: () => props.page,
  set: (v) => emit("update:page", v),
});
</script>

<template>
  <div class="sidebar">
    <div class="brand">小梦框架</div>
    <n-menu v-model:value="selected" :options="menuOptions" />
    <div class="bottom">
      <n-space vertical :size="8">
        <n-tag :type="bot.stats.bot_online ? 'success' : 'default'" size="small">
          {{ bot.stats.bot_online ? "Bot 在线" : "Bot 离线" }}
        </n-tag>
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
