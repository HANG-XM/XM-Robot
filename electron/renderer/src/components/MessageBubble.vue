<script setup>
import { computed } from "vue";

const props = defineProps({
  msg: { type: Object, required: true },
});

// 接收的消息：c2c=单聊（右侧蓝），group=群聊（左侧灰）
const isC2c = computed(() => props.msg.message_scene === "c2c");
const nickname = computed(
  () => props.msg.author?.username || props.msg.user_openid?.slice(0, 8) || "未知"
);
const timeText = computed(() =>
  new Date(props.msg.timestamp * 1000).toLocaleTimeString("zh-CN")
);
</script>

<template>
  <div class="bubble-row" :class="{ c2c: isC2c }">
    <div class="bubble">
      <div class="meta">
        <span class="nick">{{ nickname }}</span>
        <span class="scene">{{ isC2c ? "单聊" : "群聊" }}</span>
        <span class="time">{{ timeText }}</span>
      </div>
      <div class="content">{{ msg.content }}</div>
    </div>
  </div>
</template>

<style scoped>
.bubble-row { display: flex; margin: 6px 0; }
.bubble-row.c2c { justify-content: flex-end; }
.bubble {
  max-width: 70%;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(128, 128, 128, 0.15);
}
.c2c .bubble { background: rgba(24, 144, 255, 0.18); }
.meta { font-size: 11px; opacity: 0.65; margin-bottom: 4px; display: flex; gap: 8px; }
.content { white-space: pre-wrap; word-break: break-all; }
</style>
