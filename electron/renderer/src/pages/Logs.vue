<script setup>
import { NButton, NCard, NDatePicker, NInput, NRadioButton, NRadioGroup, NSelect, NSpace, NTag, useMessage } from "naive-ui";
import AppIcon from "../components/AppIcon.vue";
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
    <page-header eyebrow="Diagnostics" title="运行日志" subtitle="实时查看核心输出，按级别、时间与关键字快速定位问题。">
      <template #actions>
        <n-tag size="small" :bordered="false" type="success">实时</n-tag>
        <n-button size="small" @click="exportLogs"><template #icon><AppIcon name="download" :size="15" /></template>导出日志</n-button>
      </template>
    </page-header>

    <div class="filter-toolbar">
      <n-select v-model:value="store.levelFilter" :options="levelOptions" size="medium" style="width: 126px" />
      <n-input v-model:value="store.keyword" size="medium" placeholder="搜索日志内容或插件名" style="width: 280px">
        <template #prefix><AppIcon name="search" :size="15" /></template>
      </n-input>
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
      <span class="toolbar-spacer" />
      <n-button v-if="store.keyword || store.timeRange" size="medium" tertiary @click="store.keyword = ''; store.timeRange = null">清除筛选</n-button>
    </div>
    <n-card size="small" class="log-card" :content-style="{ height: '100%', padding: '0' }">
      <template #header><div class="log-head"><span>核心输出</span><span class="log-count">{{ store.filtered.length }} 条可见</span></div></template>
      <!-- LogView 自己按 order 反转（它同时用 order 判断「哪端是最新」）。
           这里必须传未反转的 store.filtered：传 displayed 会转两次，逆序失效。 -->
      <log-view :logs="store.filtered" :order="store.order" />
    </n-card>
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
.log-card {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  border-radius: 15px;
}
.log-card :deep(.n-card-header) { padding: 14px 16px; }
.log-card :deep(.n-card__content) { border-top: 1px solid var(--border); }
.log-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.log-count { color: var(--muted); font-size: 11px; font-weight: 400; }
</style>
