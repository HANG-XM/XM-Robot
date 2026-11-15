<script setup>
import { onMounted, ref } from "vue";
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

const wakeupOpenid = ref("");
const wakeupContent = ref("");
const waking = ref(false);

const quota = ref({ date: "", limit: 1000, items: [] });
const totalUsed = ref(0);

async function refreshQuota() {
  quota.value = await get("/api/active/quota");
  totalUsed.value = quota.value.items.reduce((sum, i) => sum + i.count, 0);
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
  const res = await window.qqbot.pickMediaFile();
  if (!res || res.cancelled) return;
  if (!res.ok) {
    message.error(`选择文件失败：${res.error || "未知错误"}`);
    return;
  }
  attachment.value = { path: res.path, name: res.name, size: res.size };
}

function clearAttachment() {
  attachment.value = null;
}

async function send() {
  if (!targetId.value) {
    message.warning("请填写目标 ID");
    return;
  }
  if (!content.value && !attachment.value) {
    message.warning("请填写内容或选择要发送的图片/文件");
    return;
  }
  sending.value = true;
  try {
    const body = {
      target_id: targetId.value,
      content: content.value,
      is_group: isGroup.value,
    };
    // 有附件时由核心先上传换 file_info，再以 msg_type=7 发送（正文可空）
    if (attachment.value) body.file_path = attachment.value.path;
    await post("/api/active/send", body);
    message.success(attachment.value ? "已发送（含附件）" : "发送成功");
    attachment.value = null;
    await refreshQuota();
  } catch (e) {
    message.error(`发送失败：${e.response?.data?.detail || e.message}`);
  } finally {
    sending.value = false;
  }
}

async function wakeup() {
  if (!wakeupOpenid.value || !wakeupContent.value) {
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
    <page-header title="主动消息" subtitle="主动发送消息与互动召回" />

    <n-card title="发送主动消息" size="small">
      <n-form label-placement="left" label-width="90">
        <n-form-item label="目标类型">
          <n-radio-group v-model:value="isGroup">
            <n-radio-button :value="false">单聊</n-radio-button>
            <n-radio-button :value="true">群聊</n-radio-button>
          </n-radio-group>
        </n-form-item>
        <n-form-item :label="isGroup ? 'group_openid' : 'user_openid'">
          <n-input v-model:value="targetId" />
        </n-form-item>
        <n-form-item label="内容"><n-input v-model:value="content" type="textarea" :rows="3" /></n-form-item>
        <n-form-item label="图片/文件">
          <div class="attach">
            <n-button size="small" :disabled="!canPick" @click="pickFile">
              {{ attachment ? "重新选择" : "选择图片/文件" }}
            </n-button>
            <template v-if="attachment">
              <span class="attach-name" :title="attachment.path">{{ attachment.name }}</span>
              <span class="attach-size">{{ formatSize(attachment.size) }}</span>
              <n-button size="small" text type="error" @click="clearAttachment">移除</n-button>
            </template>
            <span v-else class="attach-hint">可选。图片按图片发送，其它按文件发送；发送后正文可为空</span>
          </div>
        </n-form-item>
        <n-form-item>
          <n-button type="primary" :loading="sending" @click="send">发送</n-button>
        </n-form-item>
      </n-form>
    </n-card>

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
  max-width: 640px;
}
.section-gap {
  margin-top: 16px;
}
.attach {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.attach-name {
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.attach-size,
.attach-hint {
  color: #999;
  font-size: 12px;
}
</style>
