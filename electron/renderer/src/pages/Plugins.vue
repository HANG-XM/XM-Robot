<script setup>
import { computed, h, onMounted, ref } from "vue";
import {
  NAlert, NButton, NCard, NDataTable, NInput, NModal, NSpace,
  NTag, NTooltip, useDialog, useMessage,
} from "naive-ui";
import ConfigRow from "../components/ConfigRow.vue";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
import { usePluginsStore } from "../stores/plugins";

const store = usePluginsStore();
const message = useMessage();
const dialog = useDialog();

// 摘要条统计
const totalCount = computed(() => store.list.length);
const enabledCount = computed(() => store.list.filter((p) => p.enabled).length);
const disabledCount = computed(() => totalCount.value - enabledCount.value);

const showConfig = ref(false);
const configTarget = ref("");
const scanning = ref(false);

// 配置弹窗三件套：当前生效值 / toml 默认值 / schema 字段说明
const configData = ref({});
const configDefaults = ref({});
const configSchema = ref({});
// schema 表单模式：按字段渲染的模型 + 未声明字段的 JSON 补充区
const formModel = ref({});
const extraText = ref("");
// JSON 模式（插件没写 [config.schema] 时回退，与旧行为一致）
const configText = ref("");

const schemaKeys = computed(() => Object.keys(configSchema.value));
const hasSchema = computed(() => schemaKeys.value.length > 0);

// 分组渲染（0.3.31）：字段 spec 里的 group 决定归属；没写 group 的进「基础」组。
// 组顺序 = 字段在 schema 里第一次出现的顺序；只有 1 个组时平铺不套折叠面板。
const DEFAULT_GROUP = "基础";
const configGroups = computed(() => {
  const order = [];
  const map = {};
  for (const k of schemaKeys.value) {
    const g = configSchema.value[k]?.group || DEFAULT_GROUP;
    if (!(g in map)) {
      map[g] = [];
      order.push(g);
    }
    map[g].push(k);
  }
  const groups = order.map((name) => ({ name, keys: map[name] }));
  return groups;
});
const multiGroup = computed(() => configGroups.value.length > 1);
// 折叠状态：Set(组名)。打开配置时重置为空 = 全部展开
const collapsedGroups = ref(new Set());

function toggleGroup(name) {
  const next = new Set(collapsedGroups.value);
  if (next.has(name)) {
    next.delete(name);
  } else {
    next.add(name);
  }
  collapsedGroups.value = next;
}

// 悬浮工具（0.3.31）：全部折叠/展开 + ↑/↓ 组间跳转（多组时才显示）
const isAllCollapsed = computed(
  () => multiGroup.value && collapsedGroups.value.size >= configGroups.value.length
);

function toggleAllGroups() {
  collapsedGroups.value = isAllCollapsed.value
    ? new Set()
    : new Set(configGroups.value.map((g) => g.name));
}

// 组间跳转（↑ 上一组 / ↓ 下一组）：按当前滚动位置定位所在组，再滚到相邻组
const groupEls = {}; // 组名 -> DOM 元素（命令式用，不需要响应式）

function scrollParentOf(el) {
  let p = el.parentElement;
  while (p) {
    const s = getComputedStyle(p);
    if (/(auto|scroll)/.test(s.overflowY) && p.scrollHeight > p.clientHeight) return p;
    p = p.parentElement;
  }
  return null;
}

const TOOLBAR_H = 44; // sticky 工具条高度 + 余量

function scrollToGroup(delta) {
  const visible = configGroups.value
    .map((g) => g.name)
    .filter((n) => groupEls[n] && groupEls[n].offsetParent !== null); // display:none 的折叠组不可达
  if (visible.length === 0) return;
  const first = groupEls[visible[0]];
  const container = first.closest(".n-card__content") || scrollParentOf(first);
  if (!container) return;
  const cTop = container.getBoundingClientRect().top;
  const rel = (el) => el.getBoundingClientRect().top - cTop + container.scrollTop;
  // 当前组 = 顶部吸点（scrollTop + 工具条高度）之上最近的可见组
  let idx = 0;
  visible.forEach((n, i) => {
    if (rel(groupEls[n]) - TOOLBAR_H <= container.scrollTop + 2) idx = i;
  });
  const target = visible[Math.min(visible.length - 1, Math.max(0, idx + delta))];
  container.scrollTo({ top: rel(groupEls[target]) - TOOLBAR_H, behavior: "smooth" });
}

// 小组聚类（0.3.31）：组内**连续**且 subgroup 相同的字段合成一个子面板（两列并行）；
// 没写 subgroup 的字段单独成行。只在连续段聚类——被普通字段隔开的同名小组不合并。
function clusterFields(keys) {
  const runs = [];
  let i = 0;
  while (i < keys.length) {
    const sg = configSchema.value[keys[i]]?.subgroup;
    if (sg) {
      const start = i;
      while (i < keys.length && configSchema.value[keys[i]]?.subgroup === sg) i++;
      runs.push({ name: sg, keys: keys.slice(start, i) });
    } else {
      runs.push({ name: null, keys: [keys[i]] });
      i++;
    }
  }
  return runs;
}
const extraKeys = computed(() =>
  Object.keys(configData.value).filter((k) => !schemaKeys.value.includes(k))
);

function defaultText(key) {
  const d = configDefaults.value[key];
  return d === undefined ? "" : String(d);
}
function isDefault(key) {
  return formModel.value[key] === configDefaults.value[key];
}

/** 扫描插件目录，加载运行期间新放入的插件目录（无需重启框架）。 */
async function scanNew() {
  scanning.value = true;
  try {
    const res = await store.scanNew();
    if (!res?.ok) {
      message.error(`扫描失败：${res?.error || "未知错误"}`);
      return;
    }
    const loaded = res.loaded || [];
    const failed = res.failed || [];
    if (loaded.length === 0 && failed.length === 0) {
      message.info("没有发现新插件");
    } else if (loaded.length > 0 && failed.length === 0) {
      message.success(`已加载 ${loaded.length} 个新插件：${loaded.join("、")}`);
    } else if (loaded.length > 0) {
      message.warning(`加载 ${loaded.length} 个，失败 ${failed.length} 个：${failed.join("、")}`);
    } else {
      message.error(`新插件加载失败：${failed.join("、")}（详见日志）`);
    }
  } catch (e) {
    message.error(`扫描失败：${e.message}`);
  } finally {
    scanning.value = false;
  }
}

const PERMISSION_TAG_TYPE = {
  reply: "info", // 蓝
  active_message: "warning", // 橙（高权限）
  wakeup: "success", // 紫/绿
};

const columns = [
  { title: "名称", key: "name" },
  { title: "版本", key: "version" },
  { title: "描述", key: "description" },
  {
    title: "权限",
    key: "permissions",
    render: (row) => {
      const perms = row.permissions || [];
      if (perms.length === 0) {
        return h(NTag, { size: "small", type: "default" }, () => "无特殊权限");
      }
      return h(
        NSpace,
        { size: 4 },
        () => perms.map((p) => h(NTag, { size: "small", type: PERMISSION_TAG_TYPE[p] || "default" }, () => p))
      );
    },
  },
  {
    title: "状态",
    key: "enabled",
    render: (row) =>
      h(NTag, { size: "small", type: row.enabled ? "success" : "default" }, () =>
        row.enabled ? "已启用" : "已禁用"
      ),
  },
  {
    title: "命令",
    key: "commands",
    render: (row) => (row.commands || []).map((c) => "/" + c).join("  "),
  },
  {
    title: "操作",
    key: "actions",
    render: (row) =>
      h(NSpace, { size: 4 }, () => [
        h(
          NButton,
          {
            size: "tiny",
            type: row.enabled ? "warning" : "success",
            onClick: () => toggle(row),
          },
          () => (row.enabled ? "禁用" : "启用")
        ),
        h(NButton, { size: "tiny", onClick: () => reload(row) }, () => "重载"),
        h(NButton, { size: "tiny", onClick: () => openConfig(row) }, () => "配置"),
      ]),
  },
];

async function toggle(row) {
  try {
    if (row.enabled) await store.disable(row.name);
    else await store.enable(row.name);
    message.success(`${row.name} 已${row.enabled ? "禁用" : "启用"}`);
  } catch (e) {
    message.error(`操作失败：${e.message}`);
  }
}

async function reload(row) {
  try {
    const res = await store.reload(row.name);
    // 后端重载失败时仍返回 200 + {ok:false, error}，需按业务结果分流提示
    if (res && res.ok === false) {
      message.error(`重载失败：${res.error || "未知错误"}`);
      return;
    }
    message.success(`${row.name} 已重载`);
  } catch (e) {
    message.error(`重载失败：${e.message}`);
  }
}

async function openConfig(row) {
  configTarget.value = row.name;
  const res = await store.fetchConfig(row.name);
  configData.value = res.config || {};
  configDefaults.value = res.defaults || {};
  configSchema.value = res.schema || {};
  const keys = schemaKeys.value;
  // 每次打开配置弹窗都重置为全部展开、滚动归零，避免上次的手风/跳转状态掩盖配置项
  collapsedGroups.value = new Set();
  for (const n of Object.keys(groupEls)) delete groupEls[n];
  if (keys.length > 0) {
    // schema 表单：声明过的字段进表单模型；当前值缺省时回填 toml 默认值
    const model = {};
    for (const k of keys) {
      model[k] = k in configData.value ? configData.value[k] : configDefaults.value[k];
    }
    formModel.value = model;
    // 当前生效值里不在 schema 里的键（开发者没写说明的），留给 JSON 补充区
    const extra = {};
    for (const [k, v] of Object.entries(configData.value)) {
      if (!keys.includes(k)) extra[k] = v;
    }
    extraText.value = Object.keys(extra).length ? JSON.stringify(extra, null, 2) : "";
  } else {
    configText.value = JSON.stringify(configData.value, null, 2);
  }
  showConfig.value = true;
}

async function saveConfig() {
  let body;
  if (hasSchema.value) {
    body = { ...formModel.value };
    const t = extraText.value.trim();
    if (t) {
      let extra;
      try {
        extra = JSON.parse(t);
        if (extra === null || typeof extra !== "object" || Array.isArray(extra)) {
          throw new TypeError("必须是对象");
        }
      } catch (e) {
        message.error(`高级字段不是合法的 JSON 对象：${e.message}`);
        return;
      }
      Object.assign(body, extra);
    }
  } else {
    try {
      body = JSON.parse(configText.value || "{}");
    } catch (e) {
      message.error(`不是合法 JSON：${e.message}`);
      return;
    }
  }
  try {
    await store.saveConfig(configTarget.value, body);
    showConfig.value = false;
    message.success("配置已保存（与默认值相同的项不单独覆盖，跟随插件默认值升级）");
  } catch (e) {
    message.error(`保存失败：${e.message}`);
  }
}

function resetConfig() {
  dialog.warning({
    title: "恢复默认配置",
    content: `将清除「${configTarget.value}」已保存的全部覆盖项，配置回退到 plugin.toml 默认值，确定？`,
    positiveText: "恢复默认",
    negativeText: "取消",
    onPositiveClick: async () => {
      try {
        await store.resetConfig(configTarget.value);
        message.success("已恢复插件默认配置");
        await openConfig({ name: configTarget.value });
      } catch (e) {
        message.error(`恢复失败：${e.message}`);
      }
    },
  });
}

onMounted(() => store.fetchAll());
</script>

<template>
  <div>
    <page-header title="插件管理" subtitle="已加载的插件，可启用 / 禁用 / 重载 / 配置">
      <template #actions>
        <n-tooltip placement="top">
          <template #trigger>
            <n-button size="small" type="primary" :loading="scanning" @click="scanNew">
              扫描新插件
            </n-button>
          </template>
          把插件目录放进插件目录后点这里立即加载，无需重启框架（已加载的目录不会重复加载）
        </n-tooltip>
      </template>
    </page-header>

    <div class="summary">
      <span class="s-item"><i class="dot all" />共 {{ totalCount }} 个插件</span>
      <span class="s-item"><i class="dot on" />启用 {{ enabledCount }}</span>
      <span class="s-item"><i class="dot off" />禁用 {{ disabledCount }}</span>
    </div>

    <n-card size="small" :content-style="{ padding: '8px' }">
      <n-data-table :columns="columns" :data="store.list" :loading="store.loading" size="small">
        <template #empty>
          <empty-state text="还没有加载任何插件" sub="把插件目录放进插件目录，再点右上角「扫描新插件」即可加载" />
        </template>
      </n-data-table>
    </n-card>

    <n-modal v-model:show="showConfig" preset="card" :title="`插件配置：${configTarget}`" style="width: 640px">
      <n-alert type="info" :bordered="false" style="margin-bottom: 12px">
        这里编辑的是插件通过 <b>ctx.config</b> / <b>self.config</b> 读到的配置（命名空间 <code>plugin_config:{{ configTarget }}</code>）。
        保存时只记录<b>与默认值不同</b>的项——插件升级修改默认值后，没改过的项会自动跟随新默认值。
        插件自己用 <b>ctx.kv</b> 存的数据在另一个命名空间 <code>plugin:{{ configTarget }}</code>，不在这里显示，也不会被这里覆盖。
      </n-alert>

      <template v-if="hasSchema">
        <!-- 悬浮工具条（多组时显示）：全部折叠/展开 + ↑/↓ 组间跳转，sticky 于弹窗滚动区顶部 -->
        <div v-if="multiGroup" class="cfg-toolbar">
          <button
            type="button"
            class="cfg-tool-btn"
            :title="isAllCollapsed ? '全部展开' : '全部折叠'"
            @click="toggleAllGroups"
          >
            {{ isAllCollapsed ? "⊞ 全部展开" : "⊟ 全部折叠" }}
          </button>
          <button type="button" class="cfg-tool-btn" title="跳到上一组" @click="scrollToGroup(-1)">
            ↑ 上一组
          </button>
          <button type="button" class="cfg-tool-btn" title="跳到下一组" @click="scrollToGroup(1)">
            ↓ 下一组
          </button>
        </div>
        <!-- 按组渲染（0.3.31）：多组时组头可点击折叠/展开（默认全展开）；
             组内 subgroup 相同的**连续**字段合成小组面板、两列并行显示；
             单组时隐藏组头平铺，与旧版式一致 -->
        <div class="cfg-form">
          <div
            v-for="g in configGroups"
            :key="g.name"
            :ref="(el) => { if (el) groupEls[g.name] = el }"
            class="cfg-group"
          >
            <button
              v-if="multiGroup"
              type="button"
              class="cfg-group-head"
              @click="toggleGroup(g.name)"
            >
              <i class="cfg-group-arrow" :class="{ open: !collapsedGroups.has(g.name) }" />
              <span class="cfg-group-name">{{ g.name }}</span>
              <span class="cfg-group-count">{{ g.keys.length }} 项</span>
            </button>
            <div v-show="!multiGroup || !collapsedGroups.has(g.name)" class="cfg-group-body">
              <template v-for="run in clusterFields(g.keys)" :key="run.name ?? run.keys[0]">
                <!-- 小组面板：两列并行 -->
                <div v-if="run.name" class="cfg-subgroup">
                  <div class="cfg-subgroup-title">{{ run.name }}</div>
                  <div class="cfg-subgroup-grid">
                    <config-row
                      v-for="key in run.keys"
                      :key="key"
                      :field="configSchema[key]"
                      :model="formModel"
                      :k="key"
                      :default-text="defaultText(key)"
                      compact
                    >
                      <template #chip>
                        <span v-if="isDefault(key)" class="cfg-default-chip">默认值</span>
                      </template>
                    </config-row>
                  </div>
                </div>
                <!-- 普通字段：整行 -->
                <config-row
                  v-else
                  :key="run.keys[0]"
                  :field="configSchema[run.keys[0]]"
                  :model="formModel"
                  :k="run.keys[0]"
                  :default-text="defaultText(run.keys[0])"
                >
                  <template #chip>
                    <span v-if="isDefault(run.keys[0])" class="cfg-default-chip">默认值</span>
                  </template>
                </config-row>
              </template>
            </div>
          </div>
        </div>
        <template v-if="extraKeys.length || extraText">
          <div class="cfg-advance-title">高级字段（插件未提供表单说明，按 JSON 编辑）</div>
          <n-input v-model:value="extraText" type="textarea" :rows="4" placeholder="{}" />
        </template>
      </template>
      <template v-else>
        <n-input v-model:value="configText" type="textarea" :rows="12" placeholder="{}" />
        <div class="cfg-desc" style="margin-top: 6px">
          该插件未在 plugin.toml 里提供 [config.schema] 字段说明，使用 JSON 模式编辑。
        </div>
      </template>

      <template #footer>
        <n-space justify="space-between" align="center">
          <n-button size="small" @click="resetConfig">恢复默认</n-button>
          <n-space>
            <n-button @click="showConfig = false">取消</n-button>
            <n-button type="primary" @click="saveConfig">保存</n-button>
          </n-space>
        </n-space>
      </template>
    </n-modal>
  </div>
</template>

<style scoped>
.summary {
  display: flex;
  gap: 18px;
  margin: 0 2px 10px;
  font-size: 12.5px;
  color: var(--text-2);
}
.s-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}
.dot.all { background: var(--brand); }
.dot.on { background: var(--success); }
.dot.off { background: var(--muted-2); }

/* 配置表单（schema 模式） */
.cfg-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

/* 分组（0.3.31） */
.cfg-toolbar {
  position: sticky;
  top: -12px; /* 弹窗内容区自带 12px 上内边距，吸顶时贴住容器顶 */
  z-index: 5;
  display: flex;
  justify-content: flex-end;
  gap: 6px;
  margin: -12px -8px 8px 0;
  padding: 8px 8px 4px 12px;
  background: var(--surface, #fff);
  border-radius: 0 0 6px 6px;
}
.cfg-tool-btn {
  border: 1px solid var(--surface-soft, rgba(30, 45, 70, 0.12));
  background: none;
  color: var(--text-2);
  font: inherit;
  font-size: 12px;
  line-height: 1;
  padding: 5px 10px;
  border-radius: 4px;
  cursor: pointer;
  transition: color 0.15s ease, border-color 0.15s ease;
}
.cfg-tool-btn:hover {
  color: var(--text-1);
  border-color: var(--brand, #4098fc);
}
.cfg-group {
  display: flex;
  flex-direction: column;
  gap: 14px;
  /* sticky 工具条吸顶时会盖住组头，滚动跳转落点预留出它的高度 */
  scroll-margin-top: 44px;
}

/* 小组面板（0.3.31）：组内子分组，两列并行 */
.cfg-subgroup {
  border: 1px solid var(--surface-soft, rgba(30, 45, 70, 0.12));
  border-radius: 6px;
  padding: 10px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.cfg-subgroup-title {
  font-weight: 600;
  font-size: 12.5px;
  color: var(--text-2);
}
.cfg-subgroup-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px 18px;
  align-items: start;
}
.cfg-subgroup-grid .cfg-row {
  min-width: 0; /* 长占位符/长 key 不把列撑爆 */
}
.cfg-group + .cfg-group {
  margin-top: 6px;
}
.cfg-group-head {
  display: flex;
  align-items: center;
  gap: 7px;
  padding: 0;
  border: none;
  background: none;
  cursor: pointer;
  font: inherit;
  color: var(--text-1);
  text-align: left;
}
.cfg-group-arrow {
  width: 7px;
  height: 7px;
  border-right: 1.5px solid var(--muted-2);
  border-bottom: 1.5px solid var(--muted-2);
  transform: rotate(-45deg);
  flex: none;
  transition: transform 0.15s ease;
}
.cfg-group-arrow.open {
  transform: rotate(45deg);
}
.cfg-group-name {
  font-weight: 600;
  font-size: 13px;
}
.cfg-group-count {
  font-size: 11.5px;
  color: var(--muted-2);
}
.cfg-row {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.cfg-head {
  display: flex;
  align-items: center;
  gap: 8px;
}
.cfg-title {
  font-weight: 600;
  font-size: 13px;
  color: var(--text-1);
}
.cfg-key {
  font-size: 11.5px;
  color: var(--muted-2);
  background: var(--bg-3, rgba(128, 128, 128, 0.12));
  border-radius: 4px;
  padding: 1px 6px;
}
.cfg-default-chip {
  font-size: 11px;
  color: var(--muted-2);
  border: 1px solid var(--muted-2);
  border-radius: 999px;
  padding: 0 7px;
  line-height: 16px;
}
.cfg-desc {
  font-size: 12px;
  color: var(--text-2);
  line-height: 1.5;
}
.cfg-advance-title {
  margin: 14px 0 6px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--text-2);
}
</style>
