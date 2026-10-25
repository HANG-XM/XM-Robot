<script setup>
/**
 * 统一页头（第二轮优化的布局骨架件）：左侧标题+副标题，右侧动作区。
 * 8 个页面全部套用，保证版式一致；动作按钮通过 #actions 插槽放置。
 */
defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: "" },
});
</script>

<template>
  <header class="page-header">
    <div class="texts">
      <h1 class="title">{{ title }}</h1>
      <p v-if="subtitle" class="subtitle">{{ subtitle }}</p>
    </div>
    <div class="actions">
      <slot name="actions" />
    </div>
  </header>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 16px;
}
.title {
  margin: 0;
  font-size: 19px;
  font-weight: 600;
  line-height: 1.3;
  color: var(--text-1);
}
.subtitle {
  margin: 3px 0 0;
  font-size: 12.5px;
  color: var(--muted);
}
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
  padding-bottom: 2px;
}
</style>
