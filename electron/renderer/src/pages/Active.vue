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

const wakeupOpenid = ref("");
const wakeupContent = ref("");
const waking = ref(false);

const quota = ref({ date: "", limit: 1000, items: [] });
const totalUsed = ref(0);

async function refreshQuota() {
  quota.value = await get("/api/active/quota");
  totalUsed.value = quota.value.items.reduce((sum, i) => sum + i.count, 0);
}

async function send() {
  if (!targetId.value || !content.value) {
    message.warning("请填写目标 ID 与内容");
    return;
  }
  sending.value = true;
  try {
    await post("/api/active/send", {
      target_id: targetId.value,
      content: content.value,
      is_group: isGroup.value,
    });
    message.success("发送成功");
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
</style>
