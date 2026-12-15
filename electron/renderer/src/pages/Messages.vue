<script setup>
import { computed, h, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import {
  NButton,
  NCard,
  NDataTable,
  NDatePicker,
  NInput,
  NRadioButton,
  NRadioGroup,
  NSelect,
  NSpace,
  NTag,
  useMessage,
} from "naive-ui";
import CtxMenu from "../components/CtxMenu.vue";
import EmptyState from "../components/EmptyState.vue";
import MessageBubble from "../components/MessageBubble.vue";
import PageHeader from "../components/PageHeader.vue";
import AppIcon from "../components/AppIcon.vue";
import { closeCtxMenu } from "../components/ctxMenu";
import { download, get } from "../api/client";
import { useMessagesStore } from "../stores/messages";

const store = useMessagesStore();
const message = useMessage();
const mode = ref("live"); // live：实时流（原逻辑）/ history：历史检索（落库查询）

/** 时间列：当天只显示时分秒，跨天才带日期 —— 不引 dayjs，两行够用。 */
function timeCell(timestamp) {
  const d = new Date(timestamp * 1000);
  const now = new Date();
  const hms = d.toLocaleTimeString("zh-CN");
  if (d.toDateString() === now.toDateString()) return hms;
  const md = `${d.getMonth() + 1}-${String(d.getDate()).padStart(2, "0")}`;
  return `${md} ${hms}`;
}

function directionCell(row) {
  const outgoing = row.direction === "out";
  return h(NTag, { size: "tiny", bordered: false, type: outgoing ? "info" : "success" }, () => outgoing ? "发出" : "收到");
}

function sceneCell(row) {
  return h(NTag, { size: "tiny", bordered: false, type: row.message_scene === "c2c" ? "default" : "warning" }, () => row.message_scene === "c2c" ? "单聊" : "群聊");
}

// ---------- 实时流（原逻辑保持不动） ----------

const view = ref("bubble"); // bubble / table
const streamEl = ref(null);
const followLatest = ref(true);
const newMessageCount = ref(0);

function isNearLatest() {
  const el = streamEl.value;
  if (!el) return true;
  return store.order === "desc"
    ? el.scrollTop <= 48
    : el.scrollTop + el.clientHeight >= el.scrollHeight - 48;
}

function jumpToLatest() {
  const el = streamEl.value;
  if (!el) return;
  el.scrollTop = store.order === "desc" ? 0 : el.scrollHeight;
  followLatest.value = true;
  newMessageCount.value = 0;
}

function onStreamScroll() {
  followLatest.value = isNearLatest();
  if (followLatest.value) newMessageCount.value = 0;
}

// 只有真实新增消息才计数；回填、切筛选条件与切视图不应被误报成「新消息」。
watch(
  () => store.list[store.list.length - 1]?.uid,
  async (newUid, oldUid) => {
    if (!newUid || newUid === oldUid) return;
    await nextTick();
    if (!streamEl.value) return;
    const latest = store.list[store.list.length - 1];
    if (!store.filtered.some((m) => m.uid === latest?.uid)) return;
    if (followLatest.value) jumpToLatest();
    else newMessageCount.value += 1;
  }
);

// 筛选、排序与视图变化后，若用户原本就在最新端，继续保持最新端。
watch(
  [view, mode, () => store.order, () => store.sceneFilter, () => store.timeRange],
  async () => {
    await nextTick();
    if (mode.value === "live" && view.value === "bubble" && followLatest.value) jumpToLatest();
  },
  { deep: true }
);

/**
 * 附件占位文案：图片/文件类消息的 content 往往是空串（平台把附件放在
 * attachments 里），表格里只显示 content 会是一整片空白。
 * 气泡视图由 MessageBubble 直接渲染缩略图，这里只是给表格用的摘要。
 */
function mediaLabel(row) {
  const list = Array.isArray(row.media) ? row.media : [];
  if (!list.length) return "";
  const isImg = (m) =>
    String(m.content_type || "").startsWith("image/") || (m.width && m.height);
  const imgCount = list.filter(isImg).length;
  const otherCount = list.length - imgCount;
  const parts = [];
  if (imgCount) parts.push(`[图片${imgCount > 1 ? ` ×${imgCount}` : ""}]`);
  if (otherCount) parts.push(`[附件 ×${otherCount}]`);
  return parts.join(" ");
}

/** 内容列：正文 + 附件摘要；两者都空才退回媒体占位。
 *  黑名单拦截的消息加前缀标记——表格里没有气泡的虚线边可用，
 *  只能靠文字，否则和正常消息完全分辨不出。 */
function contentCell(row) {
  const text = row.content || "";
  const label = mediaLabel(row);
  const body = text && label ? `${text}  ${label}` : text || label || (row.message_type === 7 ? "[媒体消息]" : "");
  return row.blocked ? `[已拉黑·未处理] ${body}` : body;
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
    width: 78,
    render: sceneCell,
  },
  {
    title: "方向",
    key: "direction",
    width: 68,
    render: directionCell,
  },
  { title: "用户", key: "user_openid", width: 140, ellipsis: true },
  { title: "内容", key: "content", render: (row) => contentCell(row) },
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

// ---------- 历史检索（/api/messages 落库查询） ----------

const PAGE_SIZE = 50;
const historyForm = reactive({
  // 空串 = 全部。不用 null：Naive UI 的 SelectOption.value 只声明 string|number，
  // 传 null 时选择器内部状态会异常（选了「全部」显示不出来），是 0.3.24 前的老坑。
  direction: "",
  user: "",
  group: "",
  keyword: "",
  range: null, // [起, 止] epoch 毫秒
});
const historyRows = ref([]);
const historyTotal = ref(0);
const historyPage = ref(1);
const historyLoading = ref(false);
let historyQuerySeq = 0;
/** 是否已经查过一次：切 tab 时只在「还没查过」的情况下自动拉，避免每次切换都打接口。 */
const historyLoaded = ref(false);

const directionOptions = [
  { label: "全部", value: "" },
  { label: "收到", value: "in" },
  { label: "发出", value: "out" },
];

/** 把当前过滤条件拼成查询参数（检索与导出共用）。 */
function historyParams(page) {
  const q = new URLSearchParams();
  // 每个字段都 `|| ""`：控件清空后的值可能是 ""/null/undefined 任一，
  // 直接 .trim() 在 null 上会抛 TypeError，整次查询静默失败。
  const dir = historyForm.direction || "";
  const user = (historyForm.user || "").trim();
  const group = (historyForm.group || "").trim();
  const keyword = (historyForm.keyword || "").trim();
  if (dir) q.set("direction", dir);
  if (user) q.set("user_openid", user);
  if (group) q.set("group_openid", group);
  if (keyword) q.set("keyword", keyword);
  if (historyForm.range) {
    q.set("start_ts", String(Math.floor(historyForm.range[0] / 1000)));
    q.set("end_ts", String(Math.floor(historyForm.range[1] / 1000)));
  }
  if (page) q.set("page", String(page));
  q.set("page_size", String(PAGE_SIZE));
  return q;
}

async function queryHistory(page = 1) {
  const seq = ++historyQuerySeq;
  historyLoading.value = true;
  try {
    const data = await get(`/api/messages?${historyParams(page).toString()}`);
    if (seq !== historyQuerySeq) return; // 旧请求晚到：不要覆盖更新的筛选结果
    historyRows.value = data.items || [];
    historyTotal.value = data.total || 0;
    historyPage.value = data.page || page;
    historyLoaded.value = true;
  } catch (e) {
    if (seq === historyQuerySeq) message.error(`查询失败：${e.response?.data?.detail || e.message}`);
  } finally {
    if (seq === historyQuerySeq) historyLoading.value = false;
  }
}

// 切到「历史检索」就自动查一次（不带任何条件 = 最新一页）。
// 不做这一步时，用户切过去看到的是一张空表，会以为检索坏了 —— 0.3.22 修的就是这个。
watch(mode, (m) => {
  if (m === "history" && !historyLoaded.value && !historyLoading.value) {
    queryHistory(1);
  }
});

// 条件一变就自动重查（400ms 防抖）：单条件改完立刻生效，不必再点「查询」。
// 这也是「清除筛选后条件看起来还在」的根治办法 —— 清空即重查，表格不会停在旧结果。
// 必须先清掉上一个定时器，否则连续改两个条件会并发打两次接口。
let autoQueryTimer = null;
watch(
  historyForm,
  () => {
    if (mode.value !== "history") return;
    clearTimeout(autoQueryTimer);
    autoQueryTimer = setTimeout(() => queryHistory(1), 400);
  },
  { deep: true }
);
onBeforeUnmount(() => clearTimeout(autoQueryTimer));

/** 重置：一键清空全部条件，随后由上面的 watch 自动查回全量（400ms 后）。 */
function resetHistory() {
  Object.assign(historyForm, {
    direction: "",
    user: "",
    group: "",
    keyword: "",
    range: null,
  });
}

/** 导出当前过滤条件命中的全部消息（不受分页影响）。 */
async function exportHistory() {
  try {
    await download(`/api/messages/export?${historyParams().toString()}`, "messages.csv");
  } catch (e) {
    // blob 错误响应（如导出超限 400）要先读出文本再解析 detail
    let detail = e.response?.statusText || e.message;
    if (e.response?.data instanceof Blob) {
      try {
        detail = JSON.parse(await e.response.data.text()).detail || detail;
      } catch {
        /* 保留默认 detail */
      }
    }
    message.error(`导出失败：${detail}`);
  }
}

function onHistoryPage(page) {
  queryHistory(page);
}

const historyColumns = [
  {
    title: "时间",
    key: "timestamp",
    width: 150,
    render: (row) => timeCell(row.timestamp),
  },
  {
    title: "方向",
    key: "direction",
    width: 68,
    render: directionCell,
  },
  {
    title: "场景",
    key: "message_scene",
    width: 78,
    render: sceneCell,
  },
  { title: "用户", key: "user_openid", width: 150, ellipsis: true },
  { title: "群", key: "group_openid", width: 150, ellipsis: true },
  { title: "内容", key: "content", render: (row) => contentCell(row) },
];

const historyPagination = computed(() => ({
  page: historyPage.value,
  pageSize: PAGE_SIZE,
  itemCount: historyTotal.value,
}));

// 数据由 App.vue 常驻 /ws/events 写入 store；进入页面时为空则拉一次历史
onMounted(async () => {
  // 「点空白 / 失焦收右键菜单」：页面级唯一一个监听（0.3.12 前是每气泡两个，
  // 1000 条气泡 = 2000 个全局监听，每次点击全部空跑）。捕获阶段保证先于页面
  // 内其他 click 行为。菜单本体由 <ctx-menu> 渲染一份（teleport 到 body）。
  window.addEventListener("click", closeCtxMenu, true);
  window.addEventListener("blur", closeCtxMenu, true);
  if (store.list.length === 0) {
    await store.fetchRecent().catch(() => {});
  }
  await nextTick();
  if (followLatest.value) jumpToLatest();
});
onBeforeUnmount(() => {
  window.removeEventListener("click", closeCtxMenu, true);
  window.removeEventListener("blur", closeCtxMenu, true);
});
</script>

<template>
  <div class="page">
    <page-header eyebrow="Messages" title="消息流" subtitle="实时跟踪消息收发，或按用户、群聊与时间检索历史记录。">
      <template #actions>
        <n-tag v-if="mode === 'live'" size="small" :bordered="false" type="info">已加载 {{ store.list.length }} 条</n-tag>
      </template>
    </page-header>

    <div class="filter-toolbar message-toolbar">
      <n-space :size="8">
      <n-radio-group v-model:value="mode" size="small">
        <n-radio-button value="live">实时流</n-radio-button>
        <n-radio-button value="history">历史检索</n-radio-button>
      </n-radio-group>
      <template v-if="mode === 'live'">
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
        <n-button v-if="store.timeRange" size="small" tertiary @click="store.timeRange = null">清除时间</n-button>
      </template>
      </n-space>
    </div>

    <!-- 实时流：内存 store（最近 1000 条） -->
    <template v-if="mode === 'live'">
      <div v-if="view === 'bubble'" class="bubble-wrap">
        <n-card
          size="small"
          class="bubble-card"
          :content-style="{ padding: '8px', height: '100%' }"
        >
          <div ref="streamEl" class="stream-scroll" @scroll.passive="onStreamScroll">
            <div class="stream">
              <template v-for="item in displayItems" :key="item.uid">
                <div v-if="item.divider" class="day-divider"><span>{{ item.label }}</span></div>
                <message-bubble v-else v-memo="[item]" :msg="item" />
              </template>
              <empty-state
                v-if="!store.displayed.length"
                text="还没有消息，去 QQ 群里说句话试试"
                :sub="`当前只展示已加载的最近 ${store.list.length} 条，更早的记录请切换到「历史检索」`"
              />
            </div>
          </div>
        </n-card>
        <n-button
          v-if="!followLatest"
          class="jump-latest"
          size="small"
          type="primary"
          round
          @click="jumpToLatest"
        >
          {{ newMessageCount ? `回到最新（${newMessageCount} 条新消息）` : "回到最新" }}
        </n-button>
      </div>
      <div v-else class="data-surface live-table">
        <n-data-table
          :key="tableKey"
          class="modern-table"
          :columns="columns"
          :data="store.displayed"
          size="medium"
          flex-height
          :pagination="{ pageSize: 50 }"
        />
      </div>
    </template>

    <!-- 历史检索：落库全量查询 + CSV 导出 -->
    <template v-else>
      <div class="filter-toolbar history-filters">
        <n-space :size="8" align="center" :wrap="true">
          <n-select
            v-model:value="historyForm.direction"
            :options="directionOptions"
            size="small"
            style="width: 90px"
          />
          <n-input
            v-model:value="historyForm.user"
            size="small"
            placeholder="用户 openid"
            clearable
            style="width: 180px"
          />
          <n-input
            v-model:value="historyForm.group"
            size="small"
            placeholder="群 openid"
            clearable
            style="width: 180px"
          />
          <n-input
            v-model:value="historyForm.keyword"
            size="small"
            placeholder="内容关键词"
            clearable
            style="width: 180px"
            @keyup.enter="queryHistory(1)"
          />
          <n-date-picker
            v-model:value="historyForm.range"
            type="datetimerange"
            size="small"
            clearable
            style="width: 340px"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
          />
          <n-button type="primary" size="small" :loading="historyLoading" @click="queryHistory(1)">
            查询
          </n-button>
          <n-button size="small" :disabled="historyLoading" @click="resetHistory">重置</n-button>
          <n-button size="small" :disabled="historyLoading" @click="exportHistory"><template #icon><AppIcon name="download" :size="14" /></template>导出 CSV</n-button>
        </n-space>
      </div>
      <div class="data-surface history-table">
        <n-data-table
          class="modern-table"
          :columns="historyColumns"
          :data="historyRows"
          :remote="true"
          :pagination="historyPagination"
          :loading="historyLoading"
          size="medium"
          flex-height
          @update:page="onHistoryPage"
        >
          <template #empty>
            <empty-state
              text="没有符合条件的消息"
              sub="换个关键词或放宽时间范围再试；刚启动核心时库可能还是空的"
            />
          </template>
        </n-data-table>
      </div>
    </template>

    <!-- 右键菜单本体：全页只渲染这一份，开/关由共享状态驱动 -->
    <ctx-menu />
  </div>
</template>

<style scoped>
.page { display: flex; flex-direction: column; height: 100%; }
.message-toolbar :deep(.n-space) { row-gap: 10px !important; }
.history-filters { margin-bottom: 12px; }
.history-filters :deep(.n-space) { row-gap: 9px !important; }
.bubble-wrap {
  position: relative;
  display: flex;
  flex: 1;
  min-height: 0;
}
.bubble-card {
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.stream-scroll {
  height: 100%;
  overflow: auto;
  overscroll-behavior: contain;
}
.jump-latest {
  position: absolute;
  right: 16px;
  bottom: 16px;
  z-index: 3;
  box-shadow: var(--shadow-2);
}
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

/* 历史检索：过滤卡固定高，表格自己算高度。
   ── 为什么不用 flex: 1 ──
   flex: 1 的 basis 是 0%，高度依赖父链一路 height:100% 传下来；这条链断在
   n-layout-content 的滚动容器上时，表格会被算成 0 高度，而 flex-height 的表格
   在 0 高度下只剩表头 —— 实际退到 min-height 兜底（0.3.24 前是 240px，
   用户原话「现在太小了」）。这里直接用视口减去本页固定占位（上下 padding 44 +
   页头 ~51 + 工具条 ~40 + 过滤卡 ~64 + 余量 20 ≈ 220），任何父级布局下都成立。
   flex: none 是必须的：flex-basis 0% 会盖掉 height，加了等于没加。 */
.history-table {
  flex: none;
  height: calc(100vh - 286px);
  min-height: 380px;
}
.history-table :deep(.n-data-table),
.live-table :deep(.n-data-table) { height: 100%; }

/* 实时流的表格视图与历史检索对齐同高：两处都是 50 行/页的全量表格，
   高度不一样会让切换视图时眼睛要重新找位置（页头 + 工具条 ≈ 190，没有过滤卡）。 */
.live-table {
  flex: none;
  height: calc(100vh - 220px);
  min-height: 380px;
}
</style>
