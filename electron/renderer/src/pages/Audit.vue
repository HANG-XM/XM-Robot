<script setup>
import { computed, h, onMounted, ref } from "vue";
import {
  NButton,
  NCheckbox,
  NDataTable,
  NInput,
  NSpace,
  NTag,
  useMessage,
} from "naive-ui";
import PageHeader from "../components/PageHeader.vue";
import EmptyState from "../components/EmptyState.vue";
import AppIcon from "../components/AppIcon.vue";
import { get } from "../api/client";

const message = useMessage();

const PAGE_SIZE = 50;
const actionFilter = ref("");
/** 只看失败：失败排错时不必在几百条成功记录里翻。 */
const onlyFailed = ref(false);
const rows = ref([]);
const total = ref(0);
const page = ref(1);
const loading = ref(false);
let querySeq = 0;

async function query(p = 1) {
  const seq = ++querySeq;
  loading.value = true;
  try {
    const q = new URLSearchParams();
    q.set("page", String(p));
    q.set("page_size", String(PAGE_SIZE));
    if (actionFilter.value.trim()) q.set("action", actionFilter.value.trim());
    if (onlyFailed.value) q.set("only_failed", "true");
    const data = await get(`/api/audit?${q.toString()}`);
    if (seq !== querySeq) return;
    rows.value = data.items || [];
    total.value = data.total || 0;
    page.value = data.page || p;
  } catch (e) {
    if (seq === querySeq) message.error(`查询失败：${e.response?.data?.detail || e.message}`);
  } finally {
    if (seq === querySeq) loading.value = false;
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

/** 结果列：error 为空即成功。用标签而不是整行染色 —— 成功是绝大多数，染色反而吵。 */
function resultCell(row) {
  return h(
    NTag,
    { type: row.error ? "error" : "success", size: "tiny", bordered: false },
    { default: () => (row.error ? "失败" : "成功") }
  );
}

/** 详情列：失败优先显示原因；成功才显示 detail（两者同时有时 reason 更该被看见）。 */
function detailRender(row) {
  if (row.error) return h("span", { class: "err-text" }, row.error);
  return detailCell(row);
}

/** 失败行淡淡压一层底色：扫表时不用逐行读「结果」列就能定位。 */
function rowProps(row) {
  return row.error ? { class: "row-failed" } : {};
}

const columns = [
  { title: "时间", key: "created_at", width: 150, render: (r) => timeCell(r.created_at) },
  { title: "动作", key: "action", width: 160 },
  { title: "结果", key: "ok", width: 72, render: resultCell },
  { title: "目标", key: "target_id", width: 150, ellipsis: { tooltip: true }, render: (r) => r.target_id || "—" },
  { title: "场景", key: "scene", width: 70, render: (r) => r.scene || "—" },
  { title: "详情", key: "detail", ellipsis: { tooltip: true }, render: detailRender },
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
    <page-header eyebrow="Audit" title="操作记录" subtitle="追踪插件、消息、配置与数据管理操作，快速定位异常。">
      <template #actions><span class="record-count">共 {{ total }} 条记录</span></template>
    </page-header>

    <div class="filter-toolbar">
      <n-input
        v-model:value="actionFilter"
        size="medium"
        placeholder="按动作过滤，如 plugin.enable"
        clearable
        style="width: 280px"
        @keyup.enter="query(1)"
      >
        <template #prefix><AppIcon name="filter" :size="15" /></template>
      </n-input>
      <n-button type="primary" size="medium" :loading="loading" @click="query(1)">查询记录</n-button>
      <n-checkbox v-model:checked="onlyFailed" :disabled="loading" @update:checked="query(1)">
        只看失败
      </n-checkbox>
      <span class="toolbar-spacer" />
      <n-button v-if="actionFilter || onlyFailed" size="medium" tertiary @click="actionFilter = ''; onlyFailed = false; query(1)">清除筛选</n-button>
    </div>

    <div class="data-surface table">
      <n-data-table
        class="modern-table"
        :columns="columns"
        :data="rows"
        :remote="true"
        :pagination="pagination"
        :loading="loading"
        :row-props="rowProps"
        size="medium"
        flex-height
        @update:page="onPageChange"
      >
        <template #empty>
          <empty-state
            :text="onlyFailed ? '没有失败记录' : '还没有操作记录'"
            :sub="onlyFailed ? '取消「只看失败」查看全部记录' : '启用插件、发主动消息、改配置等操作都会记在这里'"
          />
        </template>
      </n-data-table>
    </div>
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
.record-count { color: var(--muted); font-size: 11.5px; }
.table {
  flex: none;
  height: calc(100vh - 238px);
  min-height: 380px;
}
.table :deep(.n-data-table) { height: 100%; }
/* 失败原因用告警色而不是纯红：它是「这次没做成」，不是系统崩了 */
.err-text { color: var(--warning); }
/* 失败行淡淡压一层底色。::v-deep 因为行是 n-data-table 内部渲染的 */
.table :deep(.row-failed td) { background: rgba(234, 179, 8, 0.06); }
</style>
