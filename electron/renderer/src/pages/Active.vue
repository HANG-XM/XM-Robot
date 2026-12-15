<script setup>
import { computed, onMounted, ref } from "vue";
import { NButton, NCard, NForm, NFormItem, NInput, NRadioButton, NRadioGroup, useMessage } from "naive-ui";
import PageHeader from "../components/PageHeader.vue";
import QuotaBar from "../components/QuotaBar.vue";
import { get, post } from "../api/client";

const message = useMessage();

const isGroup = ref(false);
const targetId = ref("");
const content = ref("");
const sending = ref(false);

// 附件：只存本地绝对路径，文件内容不进渲染进程（大文件会把内存撑爆）。
// 核心是本机进程，自己读文件走分片上传。
const attachment = ref(null); // { path, name, size }
// 纯浏览器调试时没有 preload，按钮要置灰而不是点了没反应
const canPick = typeof window !== "undefined" && !!window.qqbot?.pickMediaFile;
const canDrop = typeof window !== "undefined" && !!window.qqbot?.resolveDroppedFile;
const isDragging = ref(false);
let dragDepth = 0;

const attachmentKind = computed(() => {
  if (!attachment.value) return "";
  return /\.(png|jpe?g|gif|webp|bmp|avif)$/i.test(attachment.value.name || "") ? "图片" : "文件";
});

const wakeupOpenid = ref("");
const wakeupContent = ref("");
const waking = ref(false);

const quota = ref({ date: "", limit: 1000, items: [] });
const totalUsed = ref(0);

async function refreshQuota() {
  try {
    quota.value = await get("/api/active/quota");
    totalUsed.value = quota.value.items.reduce((sum, i) => sum + i.count, 0);
  } catch (e) {
    message.error(`读取主动消息额度失败：${e.response?.data?.detail || e.message}`);
  }
}

function formatSize(n) {
  if (!n || n < 0) return "";
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

async function pickFile() {
  if (!canPick) {
    message.warning("当前环境不支持文件选择，请在桌面客户端中使用");
    return;
  }
  try {
    const res = await window.qqbot.pickMediaFile();
    if (!res || res.cancelled) return;
    if (!res.ok) {
      message.error(`选择文件失败：${res.error || "未知错误"}`);
      return;
    }
    attachment.value = { path: res.path, name: res.name, size: res.size };
  } catch (e) {
    message.error(`选择文件失败：${e.message}`);
  }
}

function hasDraggedFiles(event) {
  return Array.from(event.dataTransfer?.types || []).includes("Files");
}

function onDragEnter(event) {
  if (!hasDraggedFiles(event) || sending.value) return;
  event.preventDefault();
  dragDepth += 1;
  isDragging.value = true;
}

function onDragOver(event) {
  if (!hasDraggedFiles(event)) return;
  event.preventDefault();
  if (event.dataTransfer) event.dataTransfer.dropEffect = sending.value ? "none" : "copy";
}

function onDragLeave(event) {
  if (!hasDraggedFiles(event)) return;
  event.preventDefault();
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) isDragging.value = false;
}

async function onDrop(event) {
  if (!hasDraggedFiles(event)) return;
  event.preventDefault();
  dragDepth = 0;
  isDragging.value = false;
  if (sending.value) return;
  if (!canDrop) {
    message.warning("当前环境不支持拖放文件，请在桌面客户端中使用");
    return;
  }
  const files = Array.from(event.dataTransfer?.files || []);
  if (files.length === 0) return;
  if (files.length > 1) {
    message.warning("一次只能发送一个附件，请只拖入一张图片或一个文件");
    return;
  }
  try {
    const res = await window.qqbot.resolveDroppedFile(files[0]);
    if (!res?.ok) {
      message.error(`读取拖放文件失败：${res?.error || "未知错误"}`);
      return;
    }
    attachment.value = { path: res.path, name: res.name, size: res.size };
    message.success(`已添加${attachmentKind.value === "图片" ? "图片" : "文件"}：${res.name}`);
  } catch (e) {
    message.error(`读取拖放文件失败：${e.message}`);
  }
}

function clearAttachment() {
  attachment.value = null;
}

async function send() {
  targetId.value = targetId.value.trim();
  if (!targetId.value) {
    message.warning("请填写目标 ID");
    return;
  }
  if (!content.value.trim() && !attachment.value) {
    message.warning("请填写内容或选择要发送的图片/文件");
    return;
  }
  sending.value = true;
  const hadAttachment = !!attachment.value;
  try {
    const body = {
      target_id: targetId.value,
      content: content.value,
      is_group: isGroup.value,
    };
    // 有附件时由核心先上传换 file_info，再以 msg_type=7 发送（正文可空）
    if (attachment.value) body.file_path = attachment.value.path;
    await post("/api/active/send", body);
    message.success(hadAttachment ? "已发送（含附件）" : "发送成功");
    content.value = "";
    attachment.value = null;
    await refreshQuota();
  } catch (e) {
    message.error(`发送失败：${e.response?.data?.detail || e.message}`);
  } finally {
    sending.value = false;
  }
}

async function wakeup() {
  wakeupOpenid.value = wakeupOpenid.value.trim();
  if (!wakeupOpenid.value || !wakeupContent.value.trim()) {
    message.warning("请填写 user_openid 与内容");
    return;
  }
  waking.value = true;
  try {
    await post("/api/active/wakeup", {
      user_openid: wakeupOpenid.value,
      content: wakeupContent.value,
    });
    message.success("互动召回已发送");
  } catch (e) {
    message.error(`发送失败：${e.response?.data?.detail || e.message}`);
  } finally {
    waking.value = false;
  }
}

onMounted(refreshQuota);
</script>

<template>
  <div class="active">
    <page-header eyebrow="Outreach" title="主动消息" subtitle="向指定用户或群聊发送消息、图片与文件，或发起互动召回。">
      <template #actions><span class="quota-badge">今日已发送 {{ totalUsed }} / {{ quota.limit }}</span></template>
    </page-header>

    <div
      class="send-card-wrap"
      :class="{ dragging: isDragging, disabled: sending }"
      @dragenter.prevent="onDragEnter"
      @dragover.prevent="onDragOver"
      @dragleave.prevent="onDragLeave"
      @drop.prevent="onDrop"
    >
    <n-card title="发送主动消息" size="small">
      <n-form label-placement="left" label-width="90">
        <n-form-item label="目标类型">
          <n-radio-group v-model:value="isGroup">
            <n-radio-button :value="false">单聊</n-radio-button>
            <n-radio-button :value="true">群聊</n-radio-button>
          </n-radio-group>
        </n-form-item>
        <n-form-item :label="isGroup ? 'group_openid' : 'user_openid'">
          <n-input
            v-model:value="targetId"
            clearable
            :placeholder="isGroup ? '填写群 group_openid' : '填写用户 user_openid'"
          />
        </n-form-item>
        <n-form-item label="内容"><n-input v-model:value="content" type="textarea" :rows="3" /></n-form-item>
        <n-form-item label="图片/文件">
          <div class="attach-drop">
            <div class="attach">
              <n-button size="small" :disabled="!canPick || sending" @click="pickFile">
                {{ attachment ? "重新选择" : "选择图片/文件" }}
              </n-button>
              <template v-if="attachment">
                <span class="attach-kind">{{ attachmentKind }}</span>
                <span class="attach-name" :title="attachment.path">{{ attachment.name }}</span>
                <span class="attach-size">{{ formatSize(attachment.size) }}</span>
                <n-button size="small" text type="error" :disabled="sending" @click="clearAttachment">移除</n-button>
              </template>
              <span v-else class="attach-hint">
                可选。图片按图片发送，其它按文件发送；也可以把单个图片或文件拖到这里
              </span>
            </div>
          </div>
        </n-form-item>
        <n-form-item>
          <n-button type="primary" :loading="sending" @click="send">发送</n-button>
        </n-form-item>
      </n-form>
    </n-card>
    <div v-if="isDragging" class="drop-mask card-drop-mask">松开以添加图片或文件</div>
    </div>

    <n-card title="互动召回（wakeup）" size="small" class="section-gap">
      <n-form label-placement="left" label-width="90">
        <n-form-item label="user_openid"><n-input v-model:value="wakeupOpenid" /></n-form-item>
        <n-form-item label="内容"><n-input v-model:value="wakeupContent" type="textarea" :rows="2" /></n-form-item>
        <n-form-item>
          <n-button :loading="waking" @click="wakeup">发送召回</n-button>
        </n-form-item>
      </n-form>
    </n-card>

    <n-card size="small" class="section-gap">
      <quota-bar :used="totalUsed" :limit="quota.limit" />
    </n-card>
  </div>
</template>

<style scoped>
.active {
  display: grid;
  max-width: 1040px;
  grid-template-columns: minmax(0, 1.55fr) minmax(280px, 1fr);
  align-items: start;
  gap: 16px;
}
.active > :deep(.page-header) { grid-column: 1 / -1; }
.send-card-wrap { grid-row: span 2; }
.quota-badge {
  display: inline-flex;
  align-items: center;
  padding: 5px 10px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--surface);
  color: var(--muted);
  font-size: 11px;
  box-shadow: var(--shadow-1);
}
.section-gap { margin-top: 0; }
.send-card-wrap {
  position: relative;
}
.send-card-wrap.dragging .attach-drop {
  border-color: var(--brand);
  background: var(--brand-soft);
}
.attach-drop {
  position: relative;
  width: 100%;
  border: 1px dashed transparent;
  border-radius: 8px;
  transition: border-color 0.15s ease, background-color 0.15s ease;
}
.card-drop-mask {
  border-radius: 12px;
}
.drop-mask {
  position: absolute;
  inset: 0;
  z-index: 2;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 13px;
  font-weight: 600;
  pointer-events: none;
}
.attach {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-height: 34px;
  padding: 4px;
}
.attach-kind {
  flex: none;
  padding: 1px 7px;
  border-radius: 999px;
  background: var(--brand-soft);
  color: var(--brand);
  font-size: 11px;
  line-height: 18px;
}
.attach-name {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.attach-size,
.attach-hint {
  color: var(--muted);
  font-size: 12px;
}
.attach-drop {
  min-height: 58px;
  padding: 10px;
  border-color: var(--border);
  background: var(--surface-soft);
}
@media (max-width: 900px) {
  .active { grid-template-columns: 1fr; }
  .send-card-wrap { grid-row: auto; }
}
</style>
