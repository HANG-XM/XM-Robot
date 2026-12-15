<script setup>
import { computed, nextTick, ref, watch } from "vue";
import EmptyState from "./EmptyState.vue";

const props = defineProps({
  logs: { type: Array, default: () => [] },
  /** asc：旧的在上（新日志往下追加）/ desc：新的在上 */
  order: { type: String, default: "asc" },
});

const box = ref(null);

/**
 * 渲染顺序。**只在渲染这一层反转，不动传进来的数组** ——
 * 父组件的存储顺序一旦被反转，日志上限的 `splice(0, n)` 就会开始砍最新日志。
 */
const shown = computed(() => (props.order === "desc" ? props.logs.slice().reverse() : props.logs));

/** 「跟着最新走」在哪一端：正序在底部，逆序在顶部。 */
function isNearLatest(el) {
  if (props.order === "desc") return el.scrollTop <= 40;
  return el.scrollTop + el.clientHeight >= el.scrollHeight - 40;
}

function jumpToLatest() {
  const el = box.value;
  if (!el) return;
  el.scrollTop = props.order === "desc" ? 0 : el.scrollHeight;
}

// 新日志到达时跟随，但**只在用户本来就贴着「最新」那一端时才跟随** ——
// 否则用户往上翻着看历史，每来一条日志就被拽回去一次，翻不动。
// 盯「最后一条元素」而不是 length：MAX_LOGS 满后是 push + splice，长度不变，
// 盯 length 的 watcher 会静默失效，跟随就停了。props.logs 恒为升序（见 D1），
// 所以最后一条永远是刚到的。
watch(
  () => props.logs[props.logs.length - 1],
  async () => {
    const el = box.value;
    if (!el) return;
    const follow = isNearLatest(el); // 必须在 DOM 更新前判断，更新后 scrollHeight 已变
    await nextTick();
    if (follow) jumpToLatest();
  }
);

// 切换正序 / 逆序后，滚动位置在两个方向上语义相反，必须重置，否则停在中间
watch(
  () => props.order,
  async () => {
    await nextTick();
    jumpToLatest();
  }
);

// 级别色走 CSS 变量（theme.js 注入），这样切深浅色时日志颜色跟着变。
// 不用 JS 常量是因为变量值在切换主题时才会更新，读一次会拿到旧值。
const COLOR_VAR = {
  INFO: "var(--muted)",
  WARNING: "var(--warning)",
  ERROR: "var(--error)",
  DEBUG: "var(--muted-2)",
};
function colorOf(level) {
  return COLOR_VAR[level] || "var(--muted)";
}
function logKey(log) {
  return log._uid || `${log.seq ?? "log"}-${log.time}-${log.message}`;
}
</script>

<template>
  <div ref="box" class="log-view">
    <div
      v-for="l in shown"
      :key="logKey(l)"
      v-memo="[l]"
      class="line"
      :class="l.level.toLowerCase()"
      :style="{ color: colorOf(l.level) }"
    >
      <span class="time">{{ l.time }}</span>
      <span class="level">[{{ l.level }}]</span>
      <span class="name">[{{ l.name }}]</span>
      <span>{{ l.message }}</span>
    </div>
    <empty-state v-if="!shown.length" text="暂无日志" sub="核心启动后，运行日志会出现在这里" />
  </div>
</template>

<style scoped>
.log-view {
  height: 100%;
  overflow: auto;
  font-family: Consolas, "Courier New", monospace;
  font-size: 12px;
  padding: 10px 12px;
}
.line { white-space: pre-wrap; word-break: break-all; line-height: 1.6; padding: 1px 6px; margin: 0 -6px; border-radius: 4px; }
.line.error { background: var(--error-soft); }
.line.warning { background: var(--warning-soft); }
.time { opacity: 0.6; margin-right: 8px; }
.level { margin-right: 6px; font-weight: 600; }
.name { margin-right: 6px; opacity: 0.8; }
.empty { opacity: 0.5; text-align: center; padding: 24px; }
</style>
