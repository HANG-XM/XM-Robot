<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { NCard, NDataTable, NDatePicker, NRadioButton, NRadioGroup, NSpace } from "naive-ui";
import CtxMenu from "../components/CtxMenu.vue";
import EmptyState from "../components/EmptyState.vue";
import MessageBubble from "../components/MessageBubble.vue";
import PageHeader from "../components/PageHeader.vue";
import { closeCtxMenu } from "../components/ctxMenu";
import { useMessagesStore } from "../stores/messages";

const store = useMessagesStore();
const view = ref("bubble"); // bubble / table

/** 时间列：当天只显示时分秒，跨天才带日期 —— 不引 dayjs，两行够用。 */
function timeCell(timestamp) {
  const d = new Date(timestamp * 1000);
  const now = new Date();
  const hms = d.toLocaleTimeString("zh-CN");
  if (d.toDateString() === now.toDateString()) return hms;
  const md = `${d.getMonth() + 1}-${String(d.getDate()).padStart(2, "0")}`;
  return `${md} ${hms}`;
}

const columns = [
  {
    title: "时间",
    key: "timestamp",
    width: 150,
    render: (row) => timeCell(row.timestamp),
  },
  {
    title: "场景",
    key: "message_scene",
    width: 70,
    render: (row) => (row.message_scene === "c2c" ? "单聊" : "群聊"),
  },
  {
    title: "方向",
    key: "direction",
    width: 60,
    render: (row) => (row.direction === "out" ? "发出" : "收到"),
  },
  { title: "用户", key: "user_openid", width: 140, ellipsis: true },
  { title: "内容", key: "content" },
];

/**
 * 表格的分页页码由 n-data-table 内部持有，改排序 / 改时间范围时它不会自己回第 1 页
 * —— 用户会停在一个已经不存在的「第 7 页」上看到空白。
 * 用 key 强制重建是最小且可靠的做法（20 行的表格重建一次看不出来）。
 */
const tableKey = computed(
  () => `${view.value}|${store.order}|${store.timeRange ? store.timeRange.join("-") : "all"}`
);

/** 跨天日期分隔标签：今天 / 昨天 / （跨年带年份的）M月D日。 */
function dayLabel(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const day = 24 * 3600 * 1000;
  const that = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  if (that === startOfToday) return "今天";
  if (that === startOfToday - day) return "昨天";
  const md = `${d.getMonth() + 1}月${d.getDate()}日`;
  return d.getFullYear() === now.getFullYear() ? md : `${d.getFullYear()}年${md}`;
}

/**
 * 气泡流渲染列表：日期变化的气泡前插入分隔线项（纯渲染层，不动 store）。
 * 逆序时（新的在上）分隔线插在「日期将要变化」的气泡前同样成立 ——
 * 逻辑只依赖相邻两条的日期字符串是否不同，与方向无关。
 */
const displayItems = computed(() => {
  const items = [];
  let lastDay = "";
  store.displayed.forEach((m, i) => {
    const day = new Date(m.timestamp * 1000).toDateString();
    if (day !== lastDay) {
      lastDay = day;
      items.push({ divider: true, uid: `d${i}-${m.timestamp}`, label: dayLabel(m.timestamp) });
    }
    items.push(m);
  });
  return items;
});

// 数据由 App.vue 常驻 /ws/events 写入 store；进入页面时为空则拉一次历史
onMounted(() => {
  if (store.list.length === 0) {
    store.fetchRecent().catch(() => {});
  }
  // 「点空白 / 失焦收右键菜单」：页面级唯一一个监听（0.3.12 前是每气泡两个，
  // 1000 条气泡 = 2000 个全局监听，每次点击全部空跑）。捕获阶段保证先于页面
  // 内其他 click 行为。菜单本体由 <ctx-menu> 渲染一份（teleport 到 body）。
  window.addEventListener("click", closeCtxMenu, true);
  window.addEventListener("blur", closeCtxMenu, true);
});
onBeforeUnmount(() => {
  window.removeEventListener("click", closeCtxMenu, true);
  window.removeEventListener("blur", closeCtxMenu, true);
});
</script>

<template>
  <div class="page">
    <page-header title="消息流" subtitle="实时收发的消息记录" />

    <n-space class="toolbar" :size="8">
      <n-radio-group v-model:value="view" size="small">
        <n-radio-button value="bubble">气泡视图</n-radio-button>
        <n-radio-button value="table">表格视图</n-radio-button>
      </n-radio-group>
      <n-radio-group v-model:value="store.sceneFilter" size="small">
        <n-radio-button value="all">全部</n-radio-button>
        <n-radio-button value="c2c">单聊</n-radio-button>
        <n-radio-button value="group">群聊</n-radio-button>
      </n-radio-group>
      <n-radio-group :value="store.order" size="small" @update:value="store.setOrder">
        <n-radio-button value="asc" title="时间正序：旧的在上">正序</n-radio-button>
        <n-radio-button value="desc" title="时间逆序：新的在上">逆序</n-radio-button>
      </n-radio-group>
      <n-date-picker
        v-model:value="store.timeRange"
        type="datetimerange"
        size="small"
        clearable
        style="width: 360px"
        start-placeholder="开始时间"
        end-placeholder="结束时间"
      />
    </n-space>

    <n-card v-if="view === 'bubble'" size="small" class="bubble-card" style="flex: 1; overflow: auto">
      <div class="stream">
        <template v-for="item in displayItems" :key="item.uid">
          <div v-if="item.divider" class="day-divider"><span>{{ item.label }}</span></div>
          <message-bubble v-else :msg="item" />
        </template>
        <empty-state
          v-if="!store.displayed.length"
          text="还没有消息，去 QQ 群里说句话试试"
          :sub="`当前只展示已加载的最近 ${store.list.length} 条，更早的记录请到「关于 → 数据目录」查看`"
        />
      </div>
    </n-card>
    <n-data-table
      v-else
      :key="tableKey"
      :columns="columns"
      :data="store.displayed"
      size="small"
      :pagination="{ pageSize: 20 }"
    />
    <!-- 右键菜单本体：全页只渲染这一份，开/关由共享状态驱动 -->
    <ctx-menu />
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
.toolbar { margin-bottom: 12px; flex: none; }
/* 气泡流：内容最大 720px 居中，超宽屏不满铺（§5.4） */
.stream { max-width: 720px; margin: 0 auto; }
/* 跨天日期分隔线：两侧细线夹日期 */
.day-divider {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 14px 0;
  color: var(--muted);
  font-size: 11px;
}
.day-divider::before,
.day-divider::after {
  content: "";
  flex: 1;
  height: 1px;
  background: var(--border);
}
</style>
