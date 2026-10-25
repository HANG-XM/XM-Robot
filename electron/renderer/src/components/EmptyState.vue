<script setup>
/**
 * 统一空状态：纯内联 SVG 圆脸（主色低透明度，深浅色自适应），不用图片资源。
 * 用于消息流、日志、插件列表、仪表盘图表的空态展示。
 */
defineProps({
  text: { type: String, required: true },
  sub: { type: String, default: "" },
});
</script>

<template>
  <div class="empty-state">
    <svg viewBox="0 0 64 64" aria-hidden="true">
      <rect x="10" y="14" width="44" height="30" rx="10" fill="none" stroke="var(--brand)" stroke-width="3" opacity="0.35" />
      <path d="M24 44v9l10-9" fill="none" stroke="var(--brand)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" opacity="0.35" />
    </svg>
    <p class="text">{{ text }}</p>
    <p v-if="sub" class="sub">{{ sub }}</p>
  </div>
</template>

<style scoped>
.empty-state {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 32px 16px;
  text-align: center;
}
svg {
  width: 64px;
  height: 64px;
}
.text {
  margin: 8px 0 0;
  font-size: 13.5px;
  color: var(--text-2);
}
.sub {
  margin: 4px 0 0;
  font-size: 12px;
  color: var(--muted);
}
</style>
