<script setup>
import AppIcon from "./AppIcon.vue";

defineProps({
  title: { type: String, required: true },
  value: { type: [String, Number], default: "-" },
  type: { type: String, default: "default" },
  icon: { type: String, default: "dashboard" },
  tint: { type: String, default: "brand" },
  hint: { type: String, default: "" },
});
</script>

<template>
  <article class="stat-card" :class="tint">
    <div class="stat-top">
      <span class="icon-chip"><AppIcon :name="icon" :size="19" /></span>
      <span v-if="hint" class="stat-hint">{{ hint }}</span>
    </div>
    <div class="stat-label">{{ title }}</div>
    <div class="stat-value" :class="type">{{ value }}</div>
  </article>
</template>

<style scoped>
.stat-card {
  position: relative;
  min-width: 0;
  overflow: hidden;
  padding: 17px 18px 18px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--surface);
  box-shadow: var(--shadow-1);
  transition: transform 160ms ease, box-shadow 160ms ease, border-color 160ms ease;
}

.stat-card::after {
  position: absolute;
  top: -28px;
  right: -24px;
  width: 92px;
  height: 92px;
  border-radius: 50%;
  background: currentColor;
  content: "";
  opacity: 0.035;
  pointer-events: none;
}

.stat-card:hover {
  border-color: color-mix(in srgb, var(--brand) 22%, var(--border));
  box-shadow: var(--shadow-2);
  transform: translateY(-1px);
}

.stat-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 15px;
}

.icon-chip {
  display: inline-flex;
  width: 34px;
  height: 34px;
  align-items: center;
  justify-content: center;
  border-radius: 10px;
  background: var(--tint-soft);
  color: var(--tint);
}

.brand { --tint: var(--brand); --tint-soft: var(--brand-soft); }
.success { --tint: var(--success); --tint-soft: var(--success-soft); }
.warning { --tint: var(--warning); --tint-soft: var(--warning-soft); }
.error { --tint: var(--error); --tint-soft: var(--error-soft); }
.info { --tint: var(--info); --tint-soft: var(--info-soft); }

.stat-hint {
  overflow: hidden;
  color: var(--muted-2);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stat-label {
  color: var(--muted);
  font-size: 12px;
}

.stat-value {
  overflow: hidden;
  margin-top: 5px;
  color: var(--text-1);
  font-size: 27px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.8px;
  line-height: 1.2;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.stat-value.success { color: var(--success); }
.stat-value.warning { color: var(--warning); }
.stat-value.error { color: var(--error); }
</style>
