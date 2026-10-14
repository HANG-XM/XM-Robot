<script setup>
import { onMounted, onUnmounted, ref } from "vue";
import { NCard, NDataTable, NRadioButton, NRadioGroup, NSpace } from "naive-ui";
import MessageBubble from "../components/MessageBubble.vue";
import { connectWs } from "../api/ws";
import { useMessagesStore } from "../stores/messages";

const store = useMessagesStore();
const view = ref("bubble"); // bubble / table
let conn = null;

const columns = [
  {
    title: "时间",
    key: "timestamp",
    width: 100,
    render: (row) => new Date(row.timestamp * 1000).toLocaleTimeString("zh-CN"),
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

onMounted(() => {
  conn = connectWs("/ws/events", (msg) => {
    if (msg.type === "message.received") store.add(msg.data);
    if (msg.type === "notify") window.qqbot.sendNotify(msg.data);
  });
});
onUnmounted(() => conn?.close());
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
    </n-space>

    <n-card v-if="view === 'bubble'" size="small" style="flex: 1; overflow: auto">
      <message-bubble v-for="(m, i) in store.filtered" :key="i" :msg="m" />
      <div v-if="!store.filtered.length" style="opacity: 0.5; text-align: center; padding: 24px">
        暂无消息（等待 QQ 消息推送）
      </div>
    </n-card>
    <n-data-table
      v-else
      :columns="columns"
      :data="store.filtered"
      size="small"
      :pagination="{ pageSize: 20 }"
    />
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
</style>
