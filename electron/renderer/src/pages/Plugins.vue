<script setup>
import { computed, onMounted, ref } from "vue";
import {
  NAlert, NButton, NInput, NModal, NSelect, NSpace,
  NTooltip, useDialog, useMessage,
} from "naive-ui";
import AppIcon from "../components/AppIcon.vue";
import ConfigRow from "../components/ConfigRow.vue";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
import { usePluginsStore } from "../stores/plugins";

const store = usePluginsStore();
const message = useMessage();
const dialog = useDialog();

// 摘要统计：不仅看插件数量，也把“能力规模”呈现出来，方便判断安装是否健康。
const totalCount = computed(() => store.list.length);
const enabledCount = computed(() => store.list.filter((p) => p.enabled).length);
const disabledCount = computed(() => totalCount.value - enabledCount.value);
const totalCommands = computed(() =>
  store.list.reduce((sum, plugin) => sum + (plugin.commands?.length || 0), 0)
);
const keyword = ref("");
const statusFilter = ref("all");
const sortBy = ref("default");
const viewMode = ref("grid");
const expanded = ref(new Set());
const sortOptions = [
  { label: "默认排序", value: "default" },
  { label: "按名称", value: "name" },
  { label: "按命令数", value: "commands" },
];

const filteredPlugins = computed(() => {
  const query = keyword.value.trim().toLowerCase();
  const result = store.list.filter((plugin) => {
    if (statusFilter.value === "enabled" && !plugin.enabled) return false;
    if (statusFilter.value === "disabled" && plugin.enabled) return false;
    if (!query) return true;
    return [plugin.name, plugin.description, plugin.version, ...(plugin.commands || [])]
      .some((value) => String(value || "").toLowerCase().includes(query));
  });
  if (sortBy.value === "name") {
    result.sort((a, b) => a.name.localeCompare(b.name, "zh-CN"));
  } else if (sortBy.value === "commands") {
    result.sort((a, b) => (b.commands?.length || 0) - (a.commands?.length || 0));
  }
  return result;
});

function pluginTone(name) {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + char.charCodeAt(0)) >>> 0;
  return hash % 6;
}

function pluginInitial(name) {
  return String(name || "?").trim().slice(0, 1).toUpperCase();
}

function commandCount(plugin) {
  return plugin.commands?.length || 0;
}

function eventCount(plugin) {
  return plugin.events?.length || 0;
}

function shownCommands(plugin) {
  const commands = plugin.commands || [];
  return expanded.value.has(plugin.name) ? commands : commands.slice(0, 5);
}

function toggleExpanded(plugin) {
  const next = new Set(expanded.value);
  if (next.has(plugin.name)) next.delete(plugin.name);
  else next.add(plugin.name);
  expanded.value = next;
}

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
  try {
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
  } catch (e) {
    message.error(`读取配置失败：${e.response?.data?.detail || e.message}`);
  }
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
    <page-header eyebrow="Extensions" title="插件管理" subtitle="管理机器人的能力模块，新插件放入目录后即可扫描加载。">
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

    <section class="plugin-overview" aria-label="插件概览">
      <div class="metric-card metric-total">
        <span class="metric-label">全部插件</span>
        <strong>{{ totalCount }}</strong>
        <span class="metric-foot">已安装的能力模块</span>
      </div>
      <div class="metric-card metric-online">
        <span class="metric-label"><i class="dot on" />已启用</span>
        <strong>{{ enabledCount }}</strong>
        <span class="metric-foot">正在参与消息处理</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">注册命令</span>
        <strong>{{ totalCommands }}</strong>
        <span class="metric-foot">可通过聊天触发</span>
      </div>
      <div class="metric-card">
        <span class="metric-label">已禁用</span>
        <strong>{{ disabledCount }}</strong>
        <span class="metric-foot">保留配置，不参与运行</span>
      </div>
    </section>

    <section class="plugin-workspace" aria-label="插件列表">
      <div class="plugin-toolbar">
        <div class="plugin-search">
          <n-input v-model:value="keyword" size="medium" placeholder="搜索名称、描述、版本或命令" clearable>
            <template #prefix><AppIcon name="search" :size="16" /></template>
          </n-input>
        </div>
        <div class="filter-segment" role="group" aria-label="按状态筛选">
          <button type="button" :class="{ active: statusFilter === 'all' }" @click="statusFilter = 'all'">全部 {{ totalCount }}</button>
          <button type="button" :class="{ active: statusFilter === 'enabled' }" @click="statusFilter = 'enabled'">启用 {{ enabledCount }}</button>
          <button type="button" :class="{ active: statusFilter === 'disabled' }" @click="statusFilter = 'disabled'">禁用 {{ disabledCount }}</button>
        </div>
        <n-select v-model:value="sortBy" :options="sortOptions" size="medium" style="width: 132px" />
        <div class="view-switch" role="group" aria-label="列表视图">
          <button type="button" :class="{ active: viewMode === 'grid' }" title="卡片视图" @click="viewMode = 'grid'"><AppIcon name="grid" :size="16" /></button>
          <button type="button" :class="{ active: viewMode === 'list' }" title="紧凑视图" @click="viewMode = 'list'"><AppIcon name="list" :size="16" /></button>
        </div>
      </div>

      <div v-if="store.loading" class="plugin-skeleton">
        <div v-for="n in 6" :key="n" class="skeleton-card"><i /><span /><span /></div>
      </div>

      <div v-else-if="filteredPlugins.length" class="plugin-collection" :class="`view-${viewMode}`">
        <article
          v-for="plugin in filteredPlugins"
          :key="plugin.name"
          class="plugin-card"
          :class="{ 'is-disabled': !plugin.enabled }"
        >
          <div class="plugin-card-head">
            <div class="plugin-avatar" :class="`tone-${pluginTone(plugin.name)}`">{{ pluginInitial(plugin.name) }}</div>
            <div class="plugin-identity">
              <div class="plugin-name-line">
                <h3>{{ plugin.name }}</h3>
                <span class="version-pill">v{{ plugin.version || "—" }}</span>
              </div>
              <span class="plugin-state" :class="{ on: plugin.enabled }"><i />{{ plugin.enabled ? "运行中" : "已禁用" }}</span>
            </div>
            <n-tooltip placement="top">
              <template #trigger>
                <button
                  type="button"
                  class="state-switch"
                  :class="{ on: plugin.enabled }"
                  :aria-label="plugin.enabled ? `禁用 ${plugin.name}` : `启用 ${plugin.name}`"
                  @click="toggle(plugin)"
                ><i /></button>
              </template>
              {{ plugin.enabled ? "点击禁用插件" : "点击启用插件" }}
            </n-tooltip>
          </div>

          <p class="plugin-description">{{ plugin.description || "这个插件还没有提供描述。" }}</p>

          <div class="plugin-facts">
            <span><AppIcon name="command" :size="14" />{{ commandCount(plugin) }} 个命令</span>
            <span><AppIcon name="bolt" :size="14" />{{ eventCount(plugin) }} 个事件</span>
            <span v-if="plugin.permissions?.length"><AppIcon name="shield" :size="14" />{{ plugin.permissions.length }} 项权限</span>
          </div>

          <div v-if="plugin.commands?.length" class="command-preview">
            <span v-for="command in shownCommands(plugin)" :key="command" class="command-chip">/{{ command }}</span>
            <button v-if="commandCount(plugin) > 5" type="button" class="command-more" @click="toggleExpanded(plugin)">
              {{ expanded.has(plugin.name) ? "收起" : `+${commandCount(plugin) - 5}` }}
            </button>
          </div>
          <div v-else class="command-empty">没有注册命令</div>

          <div class="plugin-card-footer">
            <span class="plugin-footer-hint">{{ plugin.enabled ? "已接入框架" : "暂不处理消息" }}</span>
            <div class="plugin-actions">
              <n-button size="tiny" tertiary :loading="store.loading" @click="reload(plugin)">重载</n-button>
              <n-button size="tiny" type="primary" secondary @click="openConfig(plugin)">配置</n-button>
            </div>
          </div>
        </article>
      </div>

      <empty-state
        v-else
        :icon="store.list.length ? 'search' : 'plugins'"
        :text="store.list.length ? '没有匹配的插件' : '还没有加载任何插件'"
        :sub="store.list.length ? '试试其他关键词，或切换状态筛选。' : '把插件目录放进插件目录，再点右上角「扫描新插件」即可加载。'"
      />
    </section>

    <n-modal
      v-model:show="showConfig"
      preset="card"
      :title="`插件配置：${configTarget}`"
      :mask-closable="false"
      style="width: 640px"
    >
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
.plugin-overview {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}
.metric-card {
  position: relative;
  display: flex;
  min-height: 112px;
  flex-direction: column;
  justify-content: center;
  gap: 5px;
  overflow: hidden;
  padding: 17px 19px;
  border: 1px solid var(--border);
  border-radius: 15px;
  background: var(--surface);
  box-shadow: var(--shadow-1);
}
.metric-card::after {
  position: absolute;
  top: -28px;
  right: -22px;
  width: 86px;
  height: 86px;
  border-radius: 50%;
  background: var(--brand-soft);
  content: "";
  opacity: 0.55;
}
.metric-online::after { background: var(--success-soft); }
.metric-label {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
  font-size: 12px;
}
.metric-card strong {
  position: relative;
  z-index: 1;
  color: var(--text-1);
  font-size: 28px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.8px;
  line-height: 1.15;
}
.metric-foot { color: var(--muted-2); font-size: 11px; }
.dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
}
.dot.on { background: var(--success); box-shadow: 0 0 0 3px var(--success-soft); }

.plugin-workspace {
  overflow: hidden;
  border: 1px solid var(--border);
  border-radius: 17px;
  background: var(--surface);
  box-shadow: var(--shadow-1);
}
.plugin-toolbar {
  position: sticky;
  top: -26px;
  z-index: 8;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 14px 16px;
  border-bottom: 1px solid var(--border);
  background: var(--surface);
  backdrop-filter: blur(14px);
}
.plugin-search { min-width: 220px; flex: 1; }
.filter-segment,
.view-switch {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 3px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-soft);
}
.filter-segment button,
.view-switch button {
  display: inline-flex;
  height: 30px;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 0 11px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--muted);
  font-size: 12px;
  cursor: pointer;
  transition: color 150ms ease, background-color 150ms ease, box-shadow 150ms ease;
}
.filter-segment button:hover,
.view-switch button:hover { color: var(--text-1); }
.filter-segment button.active,
.view-switch button.active {
  background: var(--surface);
  color: var(--text-1);
  box-shadow: var(--shadow-1);
}
.view-switch button { width: 32px; padding: 0; }
.plugin-collection {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  padding: 16px;
}
.plugin-card {
  display: flex;
  min-width: 0;
  flex-direction: column;
  padding: 17px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: var(--surface);
  transition: transform 160ms ease, border-color 160ms ease, box-shadow 160ms ease;
}
.plugin-card:hover {
  transform: translateY(-2px);
  border-color: var(--brand-border);
  box-shadow: var(--shadow-2);
}
.plugin-card.is-disabled { background: var(--surface-soft); }
.plugin-card.is-disabled .plugin-avatar { filter: saturate(0.35); opacity: 0.75; }
.plugin-card-head { display: flex; align-items: flex-start; gap: 11px; }
.plugin-avatar {
  display: inline-flex;
  width: 42px;
  height: 42px;
  flex: 0 0 42px;
  align-items: center;
  justify-content: center;
  border-radius: 12px;
  font-size: 18px;
  font-weight: 750;
}
.tone-0 { color: #5b7cfa; background: rgba(91, 124, 250, 0.14); }
.tone-1 { color: #9b6bdb; background: rgba(155, 107, 219, 0.14); }
.tone-2 { color: #17a67c; background: rgba(23, 166, 124, 0.14); }
.tone-3 { color: #e08a2e; background: rgba(224, 138, 46, 0.14); }
.tone-4 { color: #dc5d86; background: rgba(220, 93, 134, 0.14); }
.tone-5 { color: #358fc0; background: rgba(53, 143, 192, 0.14); }
.plugin-identity { min-width: 0; flex: 1; }
.plugin-name-line { display: flex; min-width: 0; align-items: center; gap: 7px; }
.plugin-name-line h3 {
  overflow: hidden;
  margin: 0;
  color: var(--text-1);
  font-size: 15px;
  font-weight: 650;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.version-pill {
  flex: none;
  padding: 1px 6px;
  border: 1px solid var(--border);
  border-radius: 999px;
  color: var(--muted);
  font-size: 10px;
  font-variant-numeric: tabular-nums;
}
.plugin-state {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  margin-top: 4px;
  color: var(--muted);
  font-size: 11px;
}
.plugin-state i { width: 6px; height: 6px; border-radius: 50%; background: var(--muted-2); }
.plugin-state.on { color: var(--success); }
.plugin-state.on i { background: var(--success); box-shadow: 0 0 0 3px var(--success-soft); }
.state-switch {
  position: relative;
  width: 34px;
  height: 20px;
  flex: 0 0 34px;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: var(--muted-2);
  cursor: pointer;
  transition: background-color 160ms ease;
}
.state-switch i {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: #fff;
  box-shadow: 0 1px 3px rgba(0, 0, 0, 0.2);
  transition: transform 160ms ease;
}
.state-switch.on { background: var(--success); }
.state-switch.on i { transform: translateX(14px); }
.plugin-description {
  display: -webkit-box;
  min-height: 40px;
  overflow: hidden;
  margin: 15px 0 12px;
  color: var(--text-2);
  font-size: 12.5px;
  line-height: 1.65;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}
.plugin-facts { display: flex; flex-wrap: wrap; gap: 10px 14px; color: var(--muted); font-size: 11px; }
.plugin-facts span { display: inline-flex; align-items: center; gap: 5px; }
.command-preview {
  display: flex;
  min-height: 50px;
  align-content: flex-start;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 13px;
}
.command-chip,
.command-more {
  max-width: 100%;
  overflow: hidden;
  padding: 3px 7px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--surface-soft);
  color: var(--text-2);
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.command-more { color: var(--brand); cursor: pointer; }
.command-empty { margin-top: 13px; color: var(--muted-2); font-size: 11px; }
.plugin-card-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: auto;
  padding-top: 14px;
  border-top: 1px solid var(--border);
}
.plugin-footer-hint { color: var(--muted-2); font-size: 10.5px; }
.plugin-actions { display: flex; gap: 6px; }
.plugin-collection.view-list { grid-template-columns: 1fr; gap: 8px; }
.view-list .plugin-card {
  display: grid;
  grid-template-columns: minmax(220px, 1.2fr) minmax(240px, 2fr) auto;
  align-items: center;
  gap: 16px;
  padding: 13px 16px;
}
.view-list .plugin-card:hover { transform: none; }
.view-list .plugin-description { min-height: 0; margin: 0; -webkit-line-clamp: 1; }
.view-list .plugin-facts { display: none; }
.view-list .command-preview { min-height: 0; margin-top: 7px; }
.view-list .command-chip:nth-child(n + 4) { display: none; }
.view-list .plugin-card-footer { margin-top: 0; padding-top: 0; border-top: 0; }
.view-list .plugin-footer-hint { display: none; }
.plugin-skeleton {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
  padding: 16px;
}
.skeleton-card {
  display: flex;
  height: 220px;
  flex-direction: column;
  gap: 14px;
  padding: 18px;
  border: 1px solid var(--border);
  border-radius: 14px;
}
.skeleton-card i,
.skeleton-card span {
  display: block;
  border-radius: 7px;
  background: linear-gradient(90deg, var(--surface-soft), var(--table-hover), var(--surface-soft));
  background-size: 200% 100%;
  animation: shimmer 1.4s infinite linear;
}
.skeleton-card i { width: 42px; height: 42px; }
.skeleton-card span { height: 12px; }
.skeleton-card span:last-child { width: 70%; }
@keyframes shimmer { to { background-position: -200% 0; } }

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
@media (max-width: 1240px) {
  .plugin-collection,
  .plugin-skeleton { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .view-list .plugin-card { grid-template-columns: minmax(210px, 1fr) minmax(220px, 1.4fr) auto; }
}
@media (max-width: 980px) {
  .plugin-overview { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .plugin-toolbar { flex-wrap: wrap; }
  .plugin-search { min-width: 100%; }
  .view-list .plugin-card { grid-template-columns: 1fr auto; }
  .view-list .plugin-description,
  .view-list .command-preview { display: none; }
}
@media (max-width: 720px) {
  .plugin-collection,
  .plugin-skeleton { grid-template-columns: 1fr; }
  .filter-segment { flex: 1; }
  .filter-segment button { flex: 1; padding: 0 7px; }
}
</style>
