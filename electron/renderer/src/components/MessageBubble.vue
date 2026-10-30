<script setup>
import { computed } from "vue";
import { openCtxMenu } from "./ctxMenu";

const props = defineProps({
  msg: { type: Object, required: true },
});

// 方向决定对齐：in = 收到的（左），out = 机器人发出的（右）。
// 老数据 / 回填接口缺 direction 时按 in 处理。
const isOut = computed(() => props.msg.direction === "out");
const isC2c = computed(() => props.msg.message_scene === "c2c");
const sceneText = computed(() => (isOut.value ? "发出" : isC2c.value ? "单聊" : "群聊"));
const nickname = computed(() => {
  if (isOut.value) return "机器人";
  return props.msg.author?.username || props.msg.user_openid?.slice(0, 8) || "未知";
});
const timeText = computed(() =>
  new Date(props.msg.timestamp * 1000).toLocaleTimeString("zh-CN")
);

// content 为空的媒体类消息给个占位文案：7=富媒体，8=图文卡片。
// （8 正常情况下 sender 会记成「[图文卡片] 标题」，这里只是兜底老数据/异常路径）
const emptyLabel = computed(() => {
  if (props.msg.message_type === 7) return "[媒体消息]";
  if (props.msg.message_type === 8) return "[图文卡片]";
  return "";
});

// ---------- 右键菜单 ----------
// 菜单状态与渲染在共享层（ctxMenu.js / CtxMenu.vue）：任何时刻最多一个菜单
// 开着，页面级只挂一个「点空白收菜单」监听。气泡只负责打开，不碰 window。
function onContextMenu(e) {
  openCtxMenu(e, props.msg);
}
</script>

<template>
  <div class="bubble-row" :class="{ out: isOut }" @contextmenu.prevent="onContextMenu">
    <div class="bubble" :class="{ out: isOut }">
      <div class="meta">
        <span class="nick">{{ nickname }}</span>
        <span class="scene">{{ sceneText }}</span>
        <span class="time">{{ timeText }}</span>
      </div>
      <div class="content">{{ msg.content || emptyLabel }}</div>
    </div>
  </div>
</template>

<style scoped>
.bubble-row { display: flex; margin: 10px 0; }
.bubble-row.out { justify-content: flex-end; }
/* 12px 圆角 + 收尾角不等大：发出者左下 4px、接收者右下 4px（聊天软件惯例） */
.bubble {
  max-width: 70%;
  padding: 8px 12px;
  border-radius: 12px;
  border-bottom-right-radius: 4px;
  background: var(--bubble-in);
}
.bubble.out {
  background: var(--bubble-out);
  border-bottom-left-radius: 4px;
  border-bottom-right-radius: 12px;
}
.meta {
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 4px;
  display: flex;
  align-items: center;
  gap: 8px;
}
.scene {
  padding: 0 8px;
  border-radius: 999px;
  background: var(--brand-soft);
  font-size: 11px;
  line-height: 18px;
}
.content { white-space: pre-wrap; word-break: break-all; font-size: 14px; line-height: 1.55; }
</style>
