<script setup>
import { NButton, NCard, NDatePicker, NInput, NRadioButton, NRadioGroup, NSelect, NSpace, useMessage } from "naive-ui";
import LogView from "../components/LogView.vue";
import PageHeader from "../components/PageHeader.vue";
import { useLogsStore } from "../stores/logs";

const store = useLogsStore();
const message = useMessage();

const levelOptions = [
  { label: "全部", value: "ALL" },
  { label: "DEBUG", value: "DEBUG" },
  { label: "INFO", value: "INFO" },
  { label: "WARNING", value: "WARNING" },
  { label: "ERROR", value: "ERROR" },
];

function exportLogs() {
  const text = store.exportText();
  const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `qqbot-logs-${new Date().toISOString().slice(0, 10)}.txt`;
  a.click();
  URL.revokeObjectURL(a.href);
  message.success("日志已导出");
}
</script>

<template>
  <div class="page">
    <page-header title="日志" subtitle="核心运行日志，支持过滤与导出">
      <template #actions>
        <n-button size="small" @click="exportLogs">导出</n-button>
      </template>
    </page-header>

    <n-space class="toolbar" :size="8">
      <n-select v-model:value="store.levelFilter" :options="levelOptions" size="small" style="width: 120px" />
      <n-input v-model:value="store.keyword" size="small" placeholder="关键字过滤" style="width: 240px" />
      <n-radio-group :value="store.order" size="small" @update:value="store.setOrder">
        <n-radio-button value="asc" title="时间正序：旧的在上，新日志追加到底部">正序</n-radio-button>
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
    <n-card size="small" style="flex: 1; overflow: hidden" content-style="height: 100%; padding: 0">
      <!-- LogView 自己按 order 反转（它同时用 order 判断「哪端是最新」）。
           这里必须传未反转的 store.filtered：传 displayed 会转两次，逆序失效。 -->
      <log-view :logs="store.filtered" :order="store.order" />
    </n-card>
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
.toolbar { margin-bottom: 12px; flex: none; }
</style>
