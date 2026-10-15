<script setup>
/**
 * 通知桥：把主进程转发来的分级通知显示为界面内提示。
 *
 * 必须渲染在 `n-message-provider` 内部 —— useMessage() 依赖注入的 provider，
 * 在 App.vue（provider 自身）的 setup 里调用拿不到实例。
 *
 * 分级（与 core/src/qqbot/framework/notify.py 的 LEVEL_BY_KIND 对应）：
 *   critical → error 提示，长停留（额度耗尽这类需要用户处理）
 *   warn     → warning 提示
 *   info     → info 提示
 * 同类通知 10 秒内只提示一次，避免额度耗尽按 target 逐条刷屏。
 */
import { onMounted, onUnmounted } from "vue";
import { useMessage } from "naive-ui";

const message = useMessage();
let off = null;
const lastShownAt = new Map();
const DEDUP_MS = 10 * 1000;

onMounted(() => {
  off = window.qqbot.onNotification((payload) => {
    const level = payload?.level || "warn";
    const title = payload?.title || "提示";
    const body = payload?.body || "";
    const key = `${level}|${title}|${body}`;
    const now = Date.now();
    if (now - (lastShownAt.get(key) || 0) < DEDUP_MS) return;
    lastShownAt.set(key, now);

    const text = body ? `${title}：${body}` : title;
    if (level === "critical") message.error(text, { duration: 8000 });
    else if (level === "info") message.info(text);
    else message.warning(text, { duration: 6000 });
  });
});

onUnmounted(() => off?.());
</script>

<template>
  <!-- 纯行为组件，无可见内容 -->
  <span style="display: none" />
</template>
