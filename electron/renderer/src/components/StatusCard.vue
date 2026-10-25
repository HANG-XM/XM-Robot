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
/* 状态卡：静态展示，不做悬浮动效；数值突出但克制 */
.title {
  font-size: 12px;
  color: var(--muted);
}
.value {
  font-size: 22px;
  font-weight: 600;
  margin-top: 2px;
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
}
.value.success { color: var(--success); }
.value.warning { color: var(--warning); }
.value.error { color: var(--error); }
</style>
