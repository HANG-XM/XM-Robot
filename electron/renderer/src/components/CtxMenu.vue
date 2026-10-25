<script setup>
import { computed } from "vue";
import { ctxMenu, ctxItemsFor, closeCtxMenu } from "./ctxMenu";

// 菜单项按「当前开菜单的那条消息」生成；没开着时为空
const items = computed(() => (ctxMenu.msg ? ctxItemsFor(ctxMenu.msg) : []));

/** Electron 的 file:// 不算安全上下文，navigator.clipboard 可能不存在 —— 降级到 execCommand。 */
async function copyText(text) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return;
    }
  } catch { /* 落到降级 */ }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand("copy"); } catch { /* 放弃 */ }
  document.body.removeChild(ta);
}

async function onMenuSelect(item) {
  closeCtxMenu();
  if (item.value) await copyText(item.value);
}
</script>

<template>
  <teleport to="body">
    <div
      v-if="ctxMenu.show"
      class="ctx-menu"
      :style="{ left: ctxMenu.x + 'px', top: ctxMenu.y + 'px' }"
      @click.stop
      @contextmenu.prevent
    >
      <div v-for="item in items" :key="item.key" class="ctx-item" @click="onMenuSelect(item)">
        {{ item.label }}
      </div>
    </div>
  </teleport>
</template>

<style scoped>
.ctx-menu {
  position: fixed;
  z-index: 3000;
  min-width: 160px;
  padding: 6px;
  border-radius: 12px;
  background: var(--surface, #fff);
  color: var(--text-1, inherit);
  box-shadow: var(--shadow-2, 0 4px 16px rgba(0, 0, 0, 0.25));
  user-select: none;
}
.ctx-item {
  padding: 7px 12px;
  border-radius: 8px;
  font-size: 13px;
  cursor: pointer;
  transition: background-color 0.15s var(--ease-out);
}
.ctx-item:hover { background: var(--surface-soft, rgba(128, 128, 128, 0.15)); }
</style>
