<script setup>
import { NCard } from "naive-ui";

defineProps({
  title: { type: String, required: true },
  value: { type: [String, Number], default: "-" },
  type: { type: String, default: "default" }, // success / warning / error / default
});
</script>

<template>
  <n-card size="small" class="stat-card">
    <div class="title">{{ title }}</div>
    <div class="value" :class="type">{{ value }}</div>
  </n-card>
</template>

<style scoped>
/* 大数字卡片（§六-2）：标签小、数值大；hover 上浮 2px + 阴影升一档 */
.stat-card {
  transition:
    transform 0.2s var(--ease-out),
    box-shadow 0.2s var(--ease-out);
}
.stat-card:hover {
  transform: translateY(-2px);
  box-shadow: var(--shadow-3);
}
.title {
  font-size: 12px;
  color: var(--muted);
}
.value {
  font-size: 26px;
  font-weight: 600;
  margin-top: 4px;
  line-height: 1.2;
}
.value.success { color: var(--success); }
.value.warning { color: var(--warning); }
.value.error { color: var(--error); }
</style>
