<script setup>
import { computed, h, onMounted, ref } from "vue";
import { NAlert, NButton, NCard, NDataTable, NModal, NInput, NSpace, NTag, NTooltip, useMessage } from "naive-ui";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
import { usePluginsStore } from "../stores/plugins";

const store = usePluginsStore();
const message = useMessage();

// 摘要条统计
const totalCount = computed(() => store.list.length);
const enabledCount = computed(() => store.list.filter((p) => p.enabled).length);
const disabledCount = computed(() => totalCount.value - enabledCount.value);

const showConfig = ref(false);
const configTarget = ref("");
const configText = ref("");
const scanning = ref(false);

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
  const cfg = await store.fetchConfig(row.name);
  configText.value = JSON.stringify(cfg, null, 2);
  showConfig.value = true;
}

async function saveConfig() {
  try {
    const parsed = JSON.parse(configText.value || "{}");
    await store.saveConfig(configTarget.value, parsed);
    showConfig.value = false;
    message.success("配置已保存");
  } catch (e) {
    message.error(`保存失败：${e.message}`);
  }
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

    <n-modal v-model:show="showConfig" preset="card" :title="`插件配置：${configTarget}`" style="width: 560px">
      <n-alert type="info" :bordered="false" style="margin-bottom: 12px">
        这里编辑的是插件通过 <b>ctx.config</b> / <b>self.config</b> 读到的配置（命名空间 <code>plugin_config:{{ configTarget }}</code>）。
        插件自己用 <b>ctx.kv</b> 存的数据在另一个命名空间 <code>plugin:{{ configTarget }}</code>，不在这里显示，也不会被这里覆盖。
      </n-alert>
      <n-input v-model:value="configText" type="textarea" :rows="12" placeholder="{}" />
      <template #footer>
        <n-space justify="end">
          <n-button @click="showConfig = false">取消</n-button>
          <n-button type="primary" @click="saveConfig">保存</n-button>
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
</style>
