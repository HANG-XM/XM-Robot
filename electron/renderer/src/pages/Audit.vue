<script setup>
import { computed, onMounted, ref } from "vue";
import { NButton, NCard, NDataTable, NInput, NSpace, useMessage } from "naive-ui";
import PageHeader from "../components/PageHeader.vue";
import { get } from "../api/client";

const message = useMessage();

const PAGE_SIZE = 50;
const actionFilter = ref("");
const rows = ref([]);
const total = ref(0);
const page = ref(1);
const loading = ref(false);

async function query(p = 1) {
  loading.value = true;
  try {
    const q = new URLSearchParams();
    q.set("page", String(p));
    q.set("page_size", String(PAGE_SIZE));
    if (actionFilter.value.trim()) q.set("action", actionFilter.value.trim());
    const data = await get(`/api/audit?${q.toString()}`);
    rows.value = data.items || [];
    total.value = data.total || 0;
    page.value = data.page || p;
  } catch (e) {
    message.error(`查询失败：${e.response?.data?.detail || e.message}`);
  } finally {
    loading.value = false;
  }
}

/** 时间列：当天只显示时分秒，跨天才带日期。 */
function timeCell(ts) {
  const d = new Date(ts * 1000);
  const now = new Date();
  const hms = d.toLocaleTimeString("zh-CN");
  if (d.toDateString() === now.toDateString()) return hms;
  const md = `${d.getMonth() + 1}-${String(d.getDate()).padStart(2, "0")}`;
  return `${md} ${hms}`;
}

/** 详情列：对象序列化为单行 JSON 展示（完整内容悬停可见）。 */
function detailCell(row) {
  if (row.detail == null) return "—";
  return typeof row.detail === "string" ? row.detail : JSON.stringify(row.detail);
}

const columns = [
  { title: "时间", key: "created_at", width: 150, render: (r) => timeCell(r.created_at) },
  { title: "动作", key: "action", width: 160 },
  { title: "目标", key: "target_id", width: 150, ellipsis: true, render: (r) => r.target_id || "—" },
  { title: "场景", key: "scene", width: 70, render: (r) => r.scene || "—" },
  { title: "详情", key: "detail", ellipsis: true, render: detailCell },
];

const pagination = computed(() => ({
  page: page.value,
  pageSize: PAGE_SIZE,
  itemCount: total.value,
}));

function onPageChange(p) {
  query(p);
}

onMounted(() => query(1));
</script>

<template>
  <div class="page">
    <page-header title="操作记录" subtitle="敏感操作的审计日志（插件 / 主动消息 / 配置 / 黑名单 / 清理）" />

    <n-space class="toolbar" :size="8">
      <n-input
        v-model:value="actionFilter"
        size="small"
        placeholder="按动作过滤，如 plugin.enable"
        clearable
        style="width: 240px"
        @keyup.enter="query(1)"
      />
      <n-button type="primary" size="small" :loading="loading" @click="query(1)">查询</n-button>
    </n-space>

    <n-data-table
      class="table"
      :columns="columns"
      :data="rows"
      :remote="true"
      :pagination="pagination"
      :loading="loading"
      size="small"
      flex-height
      @update:page="onPageChange"
    />
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
.toolbar { margin-bottom: 12px; flex: none; }
.table { flex: 1; min-height: 0; }
</style>
