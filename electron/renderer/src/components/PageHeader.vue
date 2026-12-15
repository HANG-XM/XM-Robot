<script setup>
defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: "" },
  eyebrow: { type: String, default: "" },
});
</script>

<template>
  <header class="page-header">
    <div class="texts">
      <span v-if="eyebrow" class="eyebrow">{{ eyebrow }}</span>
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
  flex-wrap: wrap;
  align-items: flex-end;
  justify-content: space-between;
  gap: 14px 20px;
  margin-bottom: 22px;
}

.texts {
  min-width: 0;
}

.eyebrow {
  display: block;
  margin-bottom: 5px;
  color: var(--brand);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 1.6px;
  text-transform: uppercase;
}

.title {
  margin: 0;
  color: var(--text-1);
  font-size: 25px;
  font-weight: 700;
  letter-spacing: -0.6px;
  line-height: 1.3;
}

.subtitle {
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.5;
}

.actions {
  display: flex;
  max-width: 100%;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-left: auto;
  padding-bottom: 2px;
}

@media (max-width: 640px) {
  .title {
    font-size: 22px;
  }

  .actions {
    width: 100%;
    justify-content: flex-start;
    margin-left: 0;
  }
}
</style>
