<script setup>
import { computed, h } from "vue";
import { NIcon, NMenu } from "naive-ui";
import { useBotStore } from "../stores/bot";

const props = defineProps({
  page: { type: String, required: true },
});
const emit = defineEmits(["update:page"]);

const bot = useBotStore();

/**
 * 菜单项的 renderIcon 用内联 SVG。
 * 不引图标库（@vicons 未安装，且本项目 dependencies 为空），
 * 也不在 SVG 里写 path 字符串 —— 直接 <svg><path d="..."/></svg>。
 */
const RouteIcon = (d) => () =>
  h(NIcon, { size: 17 }, { default: () => h("svg", { viewBox: "0 0 24 24" }, [h("path", { d, fill: "currentColor" })]) });

// 菜单按「监控 / 功能 / 系统」分组（naive-ui group 选项），键名不变、路由不受影响
const menuOptions = [
  {
    type: "group",
    label: "监控",
    key: "g-monitor",
    children: [
      { label: "仪表盘", key: "dashboard", icon: RouteIcon("M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z") },
      { label: "消息流", key: "messages", icon: RouteIcon("M20 2H4a2 2 0 0 0-2 2v18l4-4h14a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2z") },
      { label: "操作记录", key: "audit", icon: RouteIcon("M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm0 18a8 8 0 1 1 0-16 8 8 0 0 1 0 16zm1-13h-2v6l5 3 1-1.7-4-2.3V7z") },
      { label: "日志", key: "logs", icon: RouteIcon("M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8l-6-6zm2 16H8v-2h8v2zm0-4H8v-2h8v2zm-3-5V3.5L18.5 9H13z") },
    ],
  },
  {
    type: "group",
    label: "功能",
    key: "g-func",
    children: [
      { label: "插件管理", key: "plugins", icon: RouteIcon("M20.5 11H19V7a2 2 0 0 0-2-2h-4V3.5a2.5 2.5 0 0 0-5 0V5H4a2 2 0 0 0-2 2v3.8h1.5a2.7 2.7 0 0 1 0 5.4H2V20a2 2 0 0 0 2 2h3.8v-1.5a2.7 2.7 0 0 1 5.4 0V22H18a2 2 0 0 0 2-2v-4h1.5a2.5 2.5 0 0 0 0-5z") },
      { label: "主动消息", key: "active", icon: RouteIcon("M2.01 21L23 12 2.01 3 2 10l15 2-15 2z") },
    ],
  },
  {
    type: "group",
    label: "系统",
    key: "g-sys",
    children: [
      { label: "设置", key: "settings", icon: RouteIcon("M19.14 12.94a7.07 7.07 0 0 0 0-1.88l2.03-1.58a.5.5 0 0 0 .12-.64l-1.92-3.32a.5.5 0 0 0-.61-.22l-2.39.96a7.03 7.03 0 0 0-1.62-.94l-.36-2.54a.5.5 0 0 0-.5-.42h-3.84a.5.5 0 0 0-.5.42l-.36 2.54c-.58.24-1.12.55-1.62.94l-2.39-.96a.5.5 0 0 0-.61.22L2.65 8.84a.5.5 0 0 0 .12.64l2.03 1.58a7.07 7.07 0 0 0 0 1.88l-2.03 1.58a.5.5 0 0 0-.12.64l1.92 3.32c.13.22.39.3.61.22l2.39-.96c.5.39 1.04.7 1.62.94l.36 2.54c.04.24.25.42.5.42h3.84c.25 0 .46-.18.5-.42l.36-2.54c.58-.24 1.12-.55 1.62-.94l2.39.96c.22.08.48 0 .61-.22l1.92-3.32a.5.5 0 0 0-.12-.64l-2.03-1.58zM12 15.6A3.6 3.6 0 1 1 12 8.4a3.6 3.6 0 0 1 0 7.2z") },
      { label: "关于", key: "about", icon: RouteIcon("M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z") },
    ],
  },
];

const selected = computed({
  get: () => props.page,
  set: (v) => emit("update:page", v),
});
</script>

<template>
  <div class="sidebar">
    <div class="brand">
      <span class="logo">梦</span>
      <div class="brand-texts">
        <span class="name">小梦框架</span>
        <span class="brand-sub">QQ 机器人框架</span>
      </div>
    </div>
    <!-- mousedown 阻止默认行为：点击菜单项不再触发焦点 scrollIntoView，
         侧栏内容超高时不会出现滚动定位跳动（点击闪烁的根源） -->
    <div class="menu-scroll" @mousedown.capture.prevent>
      <n-menu v-model:value="selected" :options="menuOptions" :indent="18" />
    </div>
    <div class="bottom">
      <div class="status" :class="bot.stats.bot_online ? 'on' : 'off'">
        <span class="dot" />
        <div class="status-texts">
          <span>{{ bot.stats.bot_online ? "Bot 在线" : "Bot 离线" }}</span>
          <span class="status-sub">QQ 连接状态</span>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sidebar {
  display: flex;
  flex-direction: column;
  height: 100%;
  padding: 8px 0 0;
}
.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 18px 12px;
  flex: none;
}
.logo {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  background: var(--brand);
  color: #fff;
  font-size: 15px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.brand-texts {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.name {
  font-size: 15px;
  font-weight: 600;
  letter-spacing: 0.3px;
}
.brand-sub {
  font-size: 11px;
  color: var(--muted);
}

/* 菜单独立滚动区：侧栏内容超高时只有菜单内部滚动，
   品牌块与底部状态块始终固定可见 */
.menu-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  scrollbar-width: none;
}
.menu-scroll::-webkit-scrollbar {
  display: none;
}

/* 分组标题：小字间距灰 */
.sidebar :deep(.n-menu-item-group-title) {
  font-size: 11px;
  color: var(--muted);
  letter-spacing: 0.5px;
  padding-left: 14px;
  margin-top: 2px;
}

/* 选中项左侧 3px 圆头指示条 */
.sidebar :deep(.n-menu-item-content) {
  position: relative;
}

/* 高亮切换不做渐变：naive-ui 把选中药丸画在 ::before 伪元素上
   （menu/src/styles/index.cssr.mjs:81-92），并给它单独挂了
   transition: background-color .3s —— 容器/文字/图标上的
   transition:none 管不到伪元素，必须单独禁掉。
   否则换页时旧选中项的药丸会花 0.3s 淡出，看起来像闪了一下 */
.sidebar :deep(.n-menu-item-content),
.sidebar :deep(.n-menu-item-content-header),
.sidebar :deep(.n-menu-item-content-icon),
.sidebar :deep(.n-menu-item-content::before) {
  transition: none;
}
.sidebar :deep(.n-menu-item-content--selected::before) {
  content: "";
  position: absolute;
  left: 0;
  top: 50%;
  transform: translateY(-50%);
  width: 3px;
  height: 16px;
  border-radius: 999px;
  background: var(--brand);
}

.bottom {
  margin-top: auto;
  padding: 10px 16px 14px;
  flex: none;
}
.status {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 12.5px;
  padding: 7px 12px;
  border-radius: 8px;
  background: var(--surface-soft);
}
.status .dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
  margin-top: 5px;
  background: currentColor;
}
.status-texts {
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.status-sub {
  font-size: 10.5px;
  opacity: 0.72;
}
.status.on { color: var(--success); background: var(--success-soft); }
.status.off { color: var(--muted); }
</style>
