<script setup>
import { nextTick, ref, watch } from "vue";

const props = defineProps({
  logs: { type: Array, default: () => [] },
});

const box = ref(null);

// 新日志到达时自动滚动到底部
watch(
  () => props.logs.length,
  async () => {
    await nextTick();
    if (box.value) box.value.scrollTop = box.value.scrollHeight;
  }
);

const COLORS = { INFO: "#909399", WARNING: "#f0a020", ERROR: "#d03050", DEBUG: "#606266" };
function colorOf(level) {
  return COLORS[level] || "#909399";
}
</script>

<template>
  <div ref="box" class="log-view">
    <div v-for="(l, i) in logs" :key="i" class="line" :style="{ color: colorOf(l.level) }">
      <span class="time">{{ l.time }}</span>
      <span class="level">[{{ l.level }}]</span>
      <span class="name">[{{ l.name }}]</span>
      <span>{{ l.message }}</span>
    </div>
    <div v-if="!logs.length" class="empty">暂无日志</div>
  </div>
</template>

<style scoped>
.log-view {
  height: 100%;
  overflow: auto;
  font-family: Consolas, "Courier New", monospace;
  font-size: 12px;
  padding: 8px;
}
.line { white-space: pre-wrap; word-break: break-all; line-height: 1.6; }
.time { opacity: 0.6; margin-right: 8px; }
.level { margin-right: 6px; font-weight: 600; }
.name { margin-right: 6px; opacity: 0.8; }
.empty { opacity: 0.5; text-align: center; padding: 24px; }
</style>
