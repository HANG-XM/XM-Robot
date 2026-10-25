<script setup>
import { NCard } from "naive-ui";

/**
 * 内联图标表（与 SideBar 同策略：不引图标库，只用 path 字符串）。
 * chip：核心芯片 / bolt：脉冲速率 / plane：主动消息 / puzzle：插件
 */
const ICONS = {
  chip: "M15 9H9v6h6V9zm-2 4h-2v-2h2v2zm8-2V9h-2V7c0-1.1-.9-2-2-2h-2V3h-2v2h-2V3H9v2H7c-1.1 0-2 .9-2 2v2H3v2h2v2H3v2h2v2c0 1.1.9 2 2 2h2v2h2v-2h2v2h2v-2h2c1.1 0 2-.9 2-2v-2h2v-2h-2v-2h2zm-4 6H7V7h10v10z",
  bolt: "M13 2L4.5 12.5H11L9 22l8.5-10.5H11L13 2z",
  plane: "M2.01 21L23 12 2.01 3 2 10l15 2-15 2z",
  puzzle:
    "M20.5 11H19V7a2 2 0 0 0-2-2h-4V3.5a2.5 2.5 0 0 0-5 0V5H4a2 2 0 0 0-2 2v3.8h1.5a2.7 2.7 0 0 1 0 5.4H2V20a2 2 0 0 0 2 2h3.8v-1.5a2.7 2.7 0 0 1 5.4 0V22H18a2 2 0 0 0 2-2v-4h1.5a2.5 2.5 0 0 0 0-5z",
};

defineProps({
  title: { type: String, required: true },
  value: { type: [String, Number], default: "-" },
  type: { type: String, default: "default" }, // success / warning / error / default
  icon: { type: String, default: "" }, // ICONS 的键名
  tint: { type: String, default: "brand" }, // brand / success / warning / error
});
</script>

<template>
  <n-card size="small" class="stat-card">
    <div class="row">
      <span v-if="icon" class="chip" :class="tint">
        <svg viewBox="0 0 24 24"><path :d="ICONS[icon] || ''" fill="currentColor" /></svg>
      </span>
      <div class="texts">
        <div class="title">{{ title }}</div>
        <div class="value" :class="type">{{ value }}</div>
      </div>
    </div>
  </n-card>
</template>

<style scoped>
/* 状态卡：静态展示；左侧彩色小图标芯片提供色彩节奏（小面积点缀） */
.row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.chip {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
  margin-top: 2px;
}
.chip svg {
  width: 17px;
  height: 17px;
}
.chip.brand { color: var(--brand); background: var(--brand-soft); }
.chip.success { color: var(--success); background: var(--success-soft); }
.chip.warning { color: var(--warning); background: var(--warning-soft); }
.chip.error { color: var(--error); background: var(--error-soft); }
.texts {
  min-width: 0;
}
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
