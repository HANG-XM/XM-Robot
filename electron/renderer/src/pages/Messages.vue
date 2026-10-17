<script setup>
import { computed, onMounted, ref } from "vue";
import { NCard, NDataTable, NDatePicker, NRadioButton, NRadioGroup, NSpace } from "naive-ui";
import MessageBubble from "../components/MessageBubble.vue";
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

// 数据由 App.vue 常驻 /ws/events 写入 store；进入页面时为空则拉一次历史
onMounted(() => {
  if (store.list.length === 0) {
    store.fetchRecent().catch(() => {});
  }
});
</script>

<template>
  <div class="page">
    <n-space style="margin-bottom: 12px">
      <n-radio-group v-model:value="view" size="small">
        <n-radio-button value="bubble">气泡视图</n-radio-button>
        <n-radio-button value="table">表格视图</n-radio-button>
      </n-radio-group>
      <n-radio-group v-model:value="store.sceneFilter" size="small">
        <n-radio-button value="all">全部</n-radio-button>
        <n-radio-button value="c2c">单聊</n-radio-button>
        <n-radio-button value="group">群聊</n-radio-button>
      </n-radio-group>
      <n-radio-group v-model:value="store.order" size="small">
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

    <n-card v-if="view === 'bubble'" size="small" style="flex: 1; overflow: auto">
      <message-bubble
        v-for="(m, i) in store.displayed"
        :key="m.msg_id ? `id-${m.msg_id}` : `i-${i}`"
        :msg="m"
      />
      <div v-if="!store.displayed.length" style="opacity: 0.5; text-align: center; padding: 24px">
        当前条件下没有消息（只筛选已加载的最近 {{ store.list.length }} 条，更早的记录请到「关于 → 数据目录」查看）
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
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
</style>
