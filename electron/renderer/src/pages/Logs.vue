<script setup>
import { onMounted, onUnmounted } from "vue";
import { NButton, NCard, NInput, NSelect, NSpace, useMessage } from "naive-ui";
import LogView from "../components/LogView.vue";
import { connectWs } from "../api/ws";
import { useLogsStore } from "../stores/logs";

const store = useLogsStore();
const message = useMessage();
let conn = null;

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

onMounted(() => {
  conn = connectWs("/ws/logs", (msg) => {
    if (msg.type === "log.record") store.add(msg.data);
  });
});
onUnmounted(() => conn?.close());
</script>

<template>
  <div class="page">
    <n-space style="margin-bottom: 12px">
      <n-select v-model:value="store.levelFilter" :options="levelOptions" size="small" style="width: 120px" />
      <n-input v-model:value="store.keyword" size="small" placeholder="关键字过滤" style="width: 240px" />
      <n-button size="small" @click="exportLogs">导出</n-button>
    </n-space>
    <n-card size="small" style="flex: 1; overflow: hidden" content-style="height: 100%; padding: 0">
      <log-view :logs="store.filtered" />
    </n-card>
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
</style>
