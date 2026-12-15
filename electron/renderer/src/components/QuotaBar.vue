<script setup>
import { computed } from "vue";
import { NProgress } from "naive-ui";

const props = defineProps({
  used: { type: Number, default: 0 },
  limit: { type: Number, default: 0 },
});
const percent = computed(() => (props.limit > 0 ? Math.min(100, Math.round((props.used / props.limit) * 100)) : 0));
const remaining = computed(() => Math.max(0, props.limit - props.used));
const status = computed(() => (percent.value >= 90 ? "error" : percent.value >= 70 ? "warning" : "success"));
</script>

<template>
  <div class="quota">
    <div class="quota-head">
      <div>
        <div class="quota-title">今日主动消息额度</div>
        <div class="quota-caption">按核心所在自然日统计</div>
      </div>
      <div class="quota-numbers"><strong>{{ used }}</strong><span>/ {{ limit }}</span></div>
    </div>
    <n-progress type="line" :percentage="percent" :status="status" :show-indicator="false" />
    <div class="quota-foot">
      <span>已使用 {{ percent }}%</span>
      <span :class="{ warning: percent >= 70 }">剩余 {{ remaining }} 条</span>
    </div>
  </div>
</template>

<style scoped>
.quota-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}
.quota-title { color: var(--text-1); font-size: 13px; font-weight: 600; }
.quota-caption { margin-top: 3px; color: var(--muted); font-size: 11px; }
.quota-numbers { display: flex; align-items: baseline; gap: 4px; font-variant-numeric: tabular-nums; }
.quota-numbers strong { color: var(--text-1); font-size: 22px; line-height: 1; }
.quota-numbers span { color: var(--muted); font-size: 12px; }
.quota-foot { display: flex; justify-content: space-between; margin-top: 7px; color: var(--muted); font-size: 11px; }
.quota-foot .warning { color: var(--warning); }
</style>
