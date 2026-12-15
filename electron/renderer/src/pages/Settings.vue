<script setup>
/**
 * 设置页：基础配置 / 命令 / 窗口行为 / 外观 / 存储 / 操作。
 * 每组标题右侧标注生效方式，判断标准只有一条：**这一组的值是否写进 config.toml**。
 *   - 写进 config.toml → 需重启核心。load_settings() 只在核心启动时执行一次，
 *     Dispatcher / PluginManager / QQBotClient 拿到的都是启动时的 Settings 对象，
 *     所以每一个落盘字段都是「启动时冻结」的：appid / command_prefix /
 *     no_prefix / superusers / db_path / log_level。
 *   - 不进 config.toml（Electron 本地设置：关闭行为、主题）→ 立即生效。
 *
 * 订阅事件（intents）**不在界面里**：关掉它就是 Intents.none()，机器人一条消息都
 * 收不到，而界面上看起来一切正常 —— 这不是可以交给用户选的开关。0.3.22 起界面
 * 不再提供，核心读到历史配置里的 false 也会强制纠回 true（见 config.load_settings）。
 */
import { computed, onMounted, ref } from "vue";
import {
  NAlert, NButton, NCard, NForm, NFormItem, NInput, NModal, NRadioButton, NRadioGroup, NSelect,
  NSpace, NTag, NText,
  useDialog, useMessage,
} from "naive-ui";
import { del, get, post, put } from "../api/client";
import PageHeader from "../components/PageHeader.vue";

const props = defineProps({
  themeMode: { type: String, default: "auto" },
});
const emit = defineEmits(["set-theme"]);

const message = useMessage();
const dialog = useDialog();
const saving = ref(false);
const restarting = ref(false);
const needRestart = ref(false);
const configLoadFailed = ref(false);
// 读取配置失败时禁止保存 —— 否则渲染层会拿一份空表单覆盖掉真实配置
const loadFailed = ref(false);

const form = ref({
  appid: "",
  secret: "",
  command_prefix: "/",
  no_prefix: { private: true, group_at: true, group_all: false },
  db_path: "data/bot.db",
  superusers: [],
});

const candidateOpenids = ref([]);

// ---------- 群聊响应方式选择条（界面层三选一，落盘仍是两个布尔，config.toml 零迁移） ----------
// 读：group_all 开 → 「all」；group_at 开 → 「at」；都关 → 「off」。
//     老配置「两个都开」显示为「all」——行为等价（group_all 已覆盖 @ 的场景），无信息丢失。
// 写：off → 两个都 false；at → 仅 group_at；all → 仅 group_all（group_at 被覆盖无妨）。
const groupMode = computed({
  get() {
    const np = form.value.no_prefix;
    if (np.group_all) return "all";
    if (np.group_at) return "at";
    return "off";
  },
  set(mode) {
    form.value.no_prefix = {
      ...form.value.no_prefix,
      group_at: mode === "at",
      group_all: mode === "all",
    };
  },
});

// ---------- 私聊直发选择条（界面层两选一，落盘仍是 no_prefix.private 布尔） ----------
// 与下面的「群聊响应方式」同一个形态：无前缀命令在私聊里要不要响应。
const privateMode = computed({
  get: () => (form.value.no_prefix.private ? "on" : "off"),
  set(mode) {
    form.value.no_prefix = { ...form.value.no_prefix, private: mode === "on" };
  },
});

// ---------- 黑名单（立即生效，不走 config.toml） ----------
const blacklistEntries = ref([]);
const blacklistInput = ref("");
const blacklistBusy = ref(false);

async function loadBlacklist() {
  try {
    const data = await get("/api/blacklist");
    blacklistEntries.value = Array.isArray(data.entries) ? data.entries : [];
  } catch (e) {
    message.error(`读取黑名单失败：${e.response?.data?.detail || e.message}`);
  }
}

async function addBlacklist() {
  const id = blacklistInput.value.trim();
  if (!id) {
    message.warning("请输入要拉黑的群 openid 或用户 openid");
    return;
  }
  blacklistBusy.value = true;
  try {
    await post("/api/blacklist", { id });
    blacklistInput.value = "";
    await loadBlacklist();
    message.success("已加入黑名单，其消息将被忽略（首次会提醒一次）");
  } catch (e) {
    message.error(`添加失败：${e.response?.data?.detail || e.message}`);
  } finally {
    blacklistBusy.value = false;
  }
}

async function removeBlacklist(id) {
  blacklistBusy.value = true;
  try {
    await del(`/api/blacklist/${encodeURIComponent(id)}`);
    await loadBlacklist();
    message.success("已移出黑名单");
  } catch (e) {
    message.error(`移除失败：${e.response?.data?.detail || e.message}`);
  } finally {
    blacklistBusy.value = false;
  }
}

/** 从最近消息里筛出候选 openid —— 用户拿不到自己的 openid，这是唯一的可用来源。 */
async function loadCandidateOpenids() {
  try {
    const data = await get("/api/messages/recent?limit=200");
    const seen = new Set();
    for (const m of data.messages || []) {
      const id = m.user_openid;
      if (id && !seen.has(id)) seen.add(id);
    }
    candidateOpenids.value = [...seen].map((id) => ({ label: `${id.slice(0, 12)}…`, value: id }));
  } catch {
    candidateOpenids.value = [];
  }
}

// 重置数据库确认输入
const resetInput = ref("");
const resetting = ref(false);

const closeAction = ref("tray");
const closeActionOptions = [
  { label: "最小化到托盘", value: "tray" },
  { label: "直接退出", value: "quit" },
  { label: "每次询问", value: "ask" },
];

const themeOptions = [
  { label: "跟随系统", value: "auto" },
  { label: "深色", value: "dark" },
  { label: "浅色", value: "light" },
];

onMounted(async () => {
  try {
    const cfg = await get("/api/config");
    form.value.appid = cfg.appid || "";
    form.value.command_prefix = cfg.command_prefix ?? "/";
    form.value.no_prefix = { private: true, group_at: true, group_all: false, ...(cfg.no_prefix || {}) };
    form.value.db_path = cfg.db_path || "data/bot.db";
    form.value.superusers = Array.isArray(cfg.superusers) ? cfg.superusers : [];
  } catch (e) {
    loadFailed.value = true;
    message.error(`读取配置失败：${e.response?.data?.detail || e.message}`);
  }
  await loadCandidateOpenids();
  await loadBlacklist();
  closeAction.value = await window.qqbot.getCloseAction();
  // 配置文件损坏时高亮导入配置按钮，引导用户修复
  try {
    const status = await get("/api/status");
    configLoadFailed.value = !!status.config_load_failed;
  } catch {
    configLoadFailed.value = false;
  }
});

/** 关闭行为：立即生效，随改随存。 */
async function onCloseActionChange(v) {
  closeAction.value = v;
  const res = await window.qqbot.setCloseAction(v);
  if (res?.ok) message.success("关闭行为已更新");
  else message.error(`设置失败：${res?.error || "未知错误"}`);
}

async function save() {
  saving.value = true;
  try {
    const body = {
      appid: form.value.appid,
      command_prefix: form.value.command_prefix,
      no_prefix: { ...form.value.no_prefix },
      superusers: form.value.superusers.filter((s) => String(s || "").trim() !== ""),
    };
    if (form.value.secret) body.secret = form.value.secret;
    const res = await put("/api/config", body);
    form.value.secret = "";
    if (res?.need_restart) {
      needRestart.value = true;
      message.success("配置已保存，重启核心生效");
    } else {
      message.success("配置已保存");
    }
  } catch (e) {
    message.error(`保存失败：${e.response?.data?.detail || e.message}`);
  } finally {
    saving.value = false;
  }
}

/** 重启核心：重启期间禁用按钮；连接重建由 bot store 的 core-ready 监听完成。 */
async function restart() {
  restarting.value = true;
  try {
    const res = await window.qqbot.restartCore();
    if (res?.busy) {
      message.warning("核心正在重启中，请稍候");
      return;
    }
    if (!res?.ok) {
      message.error(`重启失败：${res?.error || "未知错误"}`);
      return;
    }
    needRestart.value = false;
    message.success("核心已重启");
  } catch (e) {
    message.error(`重启失败：${e.message}`);
  } finally {
    restarting.value = false;
  }
}

// ---------- 数据清理 ----------

/** 通用清理：messages / logs，二次确认后调用核心。 */
function confirmCleanup(type, label) {
  dialog.warning({
    title: `清空${label}`,
    content: `确定要清空${label}吗？该操作不可恢复。`,
    positiveText: "确定",
    negativeText: "取消",
    onPositiveClick: async () => {
      try {
        const res = await post("/api/storage/cleanup", { type });
        message.success(`已清空${label}，删除 ${res.deleted} 条/个`);
      } catch (e) {
        message.error(`清空失败：${e.response?.data?.detail || e.response?.data?.error || e.message}`);
      }
    },
  });
}

const showResetModal = ref(false);

/** 重置数据库：弹窗输入 RESET 后才允许执行。 */
async function doResetDatabase() {
  if (resetInput.value !== "RESET") {
    message.error("请输入 RESET 以确认");
    return;
  }
  resetting.value = true;
  try {
    const res = await post("/api/storage/cleanup", { type: "database", confirm: true });
    const detail = Object.entries(res.tables || {}).map(([t, n]) => `${t}: ${n}`).join("，");
    message.success(`数据库已重置（${detail}）`);
    showResetModal.value = false;
    resetInput.value = "";
  } catch (e) {
    message.error(`重置失败：${e.response?.data?.error || e.response?.data?.detail || e.message}`);
  } finally {
    resetting.value = false;
  }
}

// ---------- 配置导入导出 ----------

async function exportConfig() {
  const res = await window.qqbot.exportConfig();
  if (res?.cancelled) return; // 用户取消：静默
  if (res?.ok) message.success(`配置已导出到：${res.path}`);
  else message.error(`导出失败：${res?.error || "未知错误"}`);
}

async function importConfig() {
  const res = await window.qqbot.importConfig();
  if (res?.cancelled) return; // 用户取消：静默
  if (res?.ok) {
    if (res.need_restart) {
      needRestart.value = true;
      message.success("配置已导入，重启核心后生效");
    } else {
      message.success("配置已导入");
    }
  } else {
    message.error(`导入失败：${res?.error || "未知错误"}`);
  }
}
</script>

<template>
  <div class="settings">
    <page-header eyebrow="Preferences" title="设置" subtitle="配置机器人连接、消息处理规则与桌面端偏好。">
      <template #actions>
        <n-button
          v-if="needRestart"
          size="small"
          type="warning"
          :loading="restarting"
          :disabled="restarting"
          @click="restart"
        >
          重启核心
        </n-button>
        <n-tag v-if="loadFailed" size="small" type="error">读取失败，已禁用保存</n-tag>
      </template>
    </page-header>

    <n-alert v-if="loadFailed" type="error" title="配置读取失败" class="page-notice">
      为避免用空表单覆盖现有配置，保存已暂时禁用。请确认核心连接正常后刷新页面。
    </n-alert>
    <n-alert v-if="needRestart" type="warning" title="有配置等待生效" class="page-notice">
      配置已保存，但需要重启核心后才会应用。
    </n-alert>

    <div class="settings-grid">
    <n-card size="small" class="settings-card">
      <template #header>
        <n-space align="center" :size="8">
          <span>基础配置</span>
          <n-tag size="small" type="warning">需重启核心</n-tag>
        </n-space>
      </template>
      <n-form label-placement="left" label-width="110">
        <n-form-item label="AppID"><n-input v-model:value="form.appid" /></n-form-item>
        <n-form-item label="Secret">
          <n-input v-model:value="form.secret" type="password" show-password-on="click" placeholder="留空则不修改" />
        </n-form-item>
      </n-form>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>命令</span>
          <n-tag size="small" type="warning">需重启核心</n-tag>
        </n-space>
      </template>
      <n-form label-placement="left" label-width="110">
        <n-form-item label="命令前缀">
          <n-input v-model:value="form.command_prefix" placeholder="留空表示无前缀命令" />
        </n-form-item>
        <template v-if="form.command_prefix === ''">
          <n-form-item label="私聊直发">
            <n-radio-group v-model:value="privateMode" name="private-mode">
              <n-radio-button value="off">关闭</n-radio-button>
              <n-radio-button value="on">无前缀直发</n-radio-button>
            </n-radio-group>
          </n-form-item>
          <n-form-item label="群聊响应方式">
            <n-radio-group v-model:value="groupMode" name="group-mode">
              <n-radio-button value="off">关闭</n-radio-button>
              <n-radio-button value="at">仅 @机器人</n-radio-button>
              <n-radio-button value="all">全部消息</n-radio-button>
            </n-radio-group>
          </n-form-item>
          <n-alert v-if="groupMode === 'all'" type="error" :bordered="false" style="margin-bottom: 8px">
            群里所有消息都会被拿去匹配命令名，可能误触发。建议由插件自行实现匹配规则。
          </n-alert>
        </template>
      </n-form>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>权限</span>
          <n-tag size="small" type="warning">需重启核心</n-tag>
        </n-space>
      </template>
      <n-form label-placement="left" label-width="110">
        <n-form-item label="超级管理员">
          <n-space vertical style="width: 100%">
            <n-space v-for="(item, idx) in form.superusers" :key="idx" align="center" :size="8">
              <n-select
                style="width: 320px"
                filterable
                tag
                :options="candidateOpenids"
                :value="item || null"
                placeholder="粘贴或从最近消息中选择 openid"
                @update:value="(v) => (form.superusers[idx] = v)"
              />
              <n-button size="small" @click="form.superusers.splice(idx, 1)">移除</n-button>
            </n-space>
            <n-space>
              <n-button size="small" @click="form.superusers.push('')">添加</n-button>
              <n-button size="small" :disabled="!candidateOpenids.length" @click="loadCandidateOpenids">
                刷新候选
              </n-button>
            </n-space>
          </n-space>
        </n-form-item>
      </n-form>
      <n-alert type="info" :bordered="false" style="margin-top: 8px">
        超级管理员可以执行 <n-text code>permission="admin"</n-text> 与
        <n-text code>permission="superuser"</n-text> 的命令。<br />
        填的是 <b>openid</b>（形如 <n-text code>A1B2c3D4E5f6…</n-text> 的字符串），
        <b>不是 QQ 号</b> —— 从「消息」页收到过消息的用户会自动出现在上面的候选列表里。
      </n-alert>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>黑名单</span>
          <n-tag size="small" type="success">立即生效</n-tag>
        </n-space>
      </template>
      <n-space align="center" :size="8" style="margin-bottom: 8px">
        <n-input
          v-model:value="blacklistInput"
          placeholder="粘贴群 openid 或用户 openid"
          style="width: 320px"
          :disabled="blacklistBusy"
          @keyup.enter="addBlacklist"
        />
        <n-button size="small" type="primary" :loading="blacklistBusy" @click="addBlacklist">添加</n-button>
      </n-space>
      <n-space v-if="blacklistEntries.length" vertical :size="6">
        <n-space v-for="id in blacklistEntries" :key="id" align="center" :size="8">
          <n-tag size="small" type="error">{{ id }}</n-tag>
          <n-button size="tiny" :disabled="blacklistBusy" @click="removeBlacklist(id)">移除</n-button>
        </n-space>
      </n-space>
      <n-text v-else depth="3" style="font-size: 12px">黑名单为空。</n-text>
      <n-alert type="info" :bordered="false" style="margin-top: 8px">
        命中黑名单的群/用户发来的消息仍会写入消息流供审计，但不会进入插件、不匹配命令、不回复；
        仅在拉黑后对方<b>第一次</b>发消息时提醒一次「已被拉黑」，之后保持沉默。
      </n-alert>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>窗口行为</span>
          <n-tag size="small" type="success">立即生效</n-tag>
        </n-space>
      </template>
      <n-form label-placement="left" label-width="110">
        <n-form-item label="关闭窗口时">
          <n-select :value="closeAction" :options="closeActionOptions" @update:value="onCloseActionChange" />
        </n-form-item>
      </n-form>
      <n-text depth="3" style="font-size: 12px">
        选择「最小化到托盘」后，点窗口的 × 只是隐藏窗口，核心仍在后台运行，机器人不会下线；要真正退出，请右键任务栏托盘里的小梦框架图标 →「退出」。
      </n-text>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>外观</span>
          <n-tag size="small" type="success">立即生效</n-tag>
        </n-space>
      </template>
      <n-form label-placement="left" label-width="110">
        <n-form-item label="主题">
          <n-select :value="themeMode" :options="themeOptions" @update:value="(v) => emit('set-theme', v)" />
        </n-form-item>
      </n-form>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>存储</span>
          <n-tag size="small" type="warning">需重启核心</n-tag>
        </n-space>
      </template>
      <n-form label-placement="left" label-width="110">
        <n-form-item label="数据库路径">
          <n-text depth="3">{{ form.db_path }}</n-text>
        </n-form-item>
        <n-form-item label="日志路径">
          <n-text depth="3">data/logs/</n-text>
        </n-form-item>
      </n-form>
    </n-card>

    <!-- 危险操作：与常规配置视觉隔离（§5.3） -->
    <n-card size="small" class="danger-card">
      <template #header>
        <n-space align="center" :size="8">
          <span>数据清理</span>
          <n-tag size="small" type="error">危险操作</n-tag>
        </n-space>
      </template>
      <n-space>
        <n-button size="small" @click="confirmCleanup('messages', '消息历史')">清空消息历史</n-button>
        <n-button size="small" @click="confirmCleanup('logs', '日志')">清空日志</n-button>
        <n-button size="small" type="error" @click="showResetModal = true">重置数据库</n-button>
      </n-space>
    </n-card>

    <n-card size="small">
      <template #header>
        <n-space align="center" :size="8">
          <span>配置管理</span>
          <n-tag size="small" type="warning">需重启核心</n-tag>
        </n-space>
      </template>
      <n-space>
        <n-button size="small" @click="exportConfig">导出配置</n-button>
        <n-button size="small" :type="configLoadFailed ? 'error' : 'default'" :ghost="configLoadFailed" @click="importConfig">
          导入配置
        </n-button>
        <n-tag v-if="configLoadFailed" size="small" type="error">配置文件已损坏，请导入合法配置修复</n-tag>
      </n-space>
    </n-card>

    <n-modal v-model:show="showResetModal" preset="card" title="重置数据库" style="width: 400px">
      <n-text type="error">此操作将删除所有业务表数据，且不可恢复。</n-text>
      <div style="margin: 12px 0">
        <n-input v-model:value="resetInput" placeholder="请输入 RESET 以确认" />
      </div>
      <template #footer>
        <n-space justify="end">
          <n-button @click="showResetModal = false">取消</n-button>
          <n-button type="error" :disabled="resetInput !== 'RESET'" :loading="resetting" @click="doResetDatabase">确定重置</n-button>
        </n-space>
      </template>
    </n-modal>
    </div>

    <div class="save-dock">
      <div class="save-status">
        <span class="save-dot" :class="{ pending: needRestart }" />
        <span>{{ needRestart ? "配置已保存，等待重启核心" : "连接与命令配置保存后需重启核心生效" }}</span>
      </div>
      <n-button size="small" type="primary" :loading="saving" :disabled="loadFailed" @click="save">保存配置</n-button>
    </div>
  </div>
</template>

<style scoped>
.settings {
  width: 100%;
  max-width: 1080px;
  padding-bottom: 76px;
}
.settings-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: 16px;
}
.settings-grid > :deep(.n-card) {
  height: 100%;
}
.settings-grid > :deep(.danger-card) {
  background: var(--error-soft);
}
.save-dock {
  position: fixed;
  z-index: 8;
  right: 28px;
  bottom: 20px;
  left: calc(236px + 28px);
  display: flex;
  max-width: 1024px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 11px 13px 11px 16px;
  margin-left: auto;
  border: 1px solid var(--border);
  border-radius: 13px;
  background: color-mix(in srgb, var(--surface) 92%, transparent);
  box-shadow: var(--shadow-3);
  backdrop-filter: blur(16px);
}
:global(.app-frame.sidebar-compact) .save-dock { left: 96px; }
:global(.app-frame.narrow) .save-dock { right: 20px; }
.save-status { display: flex; align-items: center; gap: 8px; color: var(--muted); font-size: 11.5px; }
.save-dot { width: 7px; height: 7px; flex: none; border-radius: 50%; background: var(--success); }
.save-dot.pending { background: var(--warning); }
@media (max-width: 900px) {
  .settings-grid { grid-template-columns: 1fr; }
}
</style>
