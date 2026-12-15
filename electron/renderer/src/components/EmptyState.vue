<script setup>
import AppIcon from "./AppIcon.vue";
defineProps({
  text: { type: String, required: true },
  sub: { type: String, default: "" },
  icon: { type: String, default: "messages" },
});
</script>

<template>
  <div class="empty-state">
    <div class="empty-icon"><AppIcon :name="icon" :size="27" /></div>
    <p class="text">{{ text }}</p>
    <p v-if="sub" class="sub">{{ sub }}</p>
    <slot />
  </div>
</template>

<style scoped>
.empty-state {
  display: flex;
  min-height: 180px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 30px 20px;
  text-align: center;
}

.empty-icon {
  display: flex;
  width: 58px;
  height: 58px;
  align-items: center;
  justify-content: center;
  margin-bottom: 14px;
  border: 1px solid color-mix(in srgb, var(--brand) 14%, var(--border));
  border-radius: 18px;
  background: linear-gradient(145deg, var(--surface), var(--brand-soft));
  box-shadow: var(--shadow-1);
  color: var(--brand);
  transform: rotate(-4deg);
}

.text {
  margin: 0;
  color: var(--text-2);
  font-size: 13.5px;
  font-weight: 500;
}

.sub {
  max-width: 460px;
  margin: 7px 0 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
}
</style>
