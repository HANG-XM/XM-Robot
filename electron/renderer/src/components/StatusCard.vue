<script setup>
import { NCard } from "naive-ui";

defineProps({
  title: { type: String, required: true },
  value: { type: [String, Number], default: "-" },
  type: { type: String, default: "default" }, // success / warning / error / default
});
</script>

<template>
  <n-card size="small">
    <div class="title">{{ title }}</div>
    <div class="value" :class="type">{{ value }}</div>
  </n-card>
</template>

<style scoped>
.title {
  font-size: 13px;
  opacity: 0.7;
}
.value {
  font-size: 24px;
  font-weight: 600;
  margin-top: 4px;
}
.value.success { color: var(--success); }
.value.warning { color: var(--warning); }
.value.error { color: var(--error); }
</style>
