<script setup>
import { computed } from "vue";
import { NProgress } from "naive-ui";

const props = defineProps({
  used: { type: Number, default: 0 },
  limit: { type: Number, default: 0 },
});

const percent = computed(() =>
  props.limit > 0 ? Math.min(100, Math.round((props.used / props.limit) * 100)) : 0
);
const status = computed(() => (percent.value >= 90 ? "error" : percent.value >= 70 ? "warning" : "success"));
</script>

<template>
  <div class="quota">
    <div class="label">今日主动消息额度：{{ used }} / {{ limit }}</div>
    <n-progress type="line" :percentage="percent" :status="status" :show-indicator="false" />
  </div>
</template>

<style scoped>
.label { font-size: 13px; margin-bottom: 8px; color: var(--text-2); }
</style>
