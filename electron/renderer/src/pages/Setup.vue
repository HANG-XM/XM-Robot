<script setup>
/**
 * 首次运行引导页：config/config.toml 不存在时展示。
 * 流程：填写 appid/secret -> 测试连接（不保存）-> 保存 -> 重启核心 -> 进入主界面。
 */
import { reactive, ref } from "vue";
import {
  NAlert, NButton, NCard, NForm, NFormItem, NInput, NSpace, NSwitch, NText, useMessage,
} from "naive-ui";
import PageHeader from "../components/PageHeader.vue";
import { post, put } from "../api/client";

const emit = defineEmits(["setup-done"]);
const message = useMessage();

const form = reactive({
  appid: "",
  secret: "",
  intents: true,
});

// 测试状态：idle / testing / ok / fail
const testState = ref("idle");
const botName = ref("");
const testError = ref("");

const saving = ref(false);

/** 表单内容变化后需重新测试。 */
function onFormChange() {
  testState.value = "idle";
  botName.value = "";
  testError.value = "";
}

/** 用当前表单的凭据测试与 QQ 平台的连通性（不保存配置）。 */
async function testConnection() {
  testState.value = "testing";
  testError.value = "";
  try {
    const res = await post("/api/test-connection", {
      appid: form.appid,
      secret: form.secret,
      intents: form.intents,
    });
    if (res?.ok) {
      testState.value = "ok";
      botName.value = res.bot_name || "";
    } else {
      testState.value = "fail";
      testError.value = res?.error || "连接失败";
    }
  } catch (e) {
    testState.value = "fail";
    testError.value = e.response?.data?.detail || e.message;
  }
}

/** 保存并进入：保存配置 -> 重启核心 -> 等待 core-ready -> 跳转主界面。 */
async function saveAndEnter() {
  saving.value = true;
  try {
    await put("/api/config", {
      appid: form.appid,
      secret: form.secret,
      intents: form.intents,
    });
    const res = await window.qqbot.restartCore();
    // restartCore 在握手成功（core-ready 已广播）后返回
    if (!res?.ok) {
      message.error(`重启失败：${res?.error || "未知错误"}`);
      return;
    }
    message.success("核心已重启");
    emit("setup-done");
  } catch (e) {
    message.error(`保存失败：${e.response?.data?.detail || e.message}`);
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <div class="setup">
    <page-header title="首次运行引导" subtitle="三步接入：填写凭证 → 测试连接 → 保存进入" />
    <n-card style="max-width: 520px; margin: 24px auto 0">
    <n-space vertical size="large">
      <n-text depth="3">
        尚未检测到配置。请填写 QQ 开放平台凭证，先测试连接，通过后即可保存并进入主界面。
      </n-text>
      <n-form label-placement="left" label-width="100">
        <n-form-item label="AppID" required>
          <n-input v-model:value="form.appid" placeholder="QQ 开放平台 AppID" @update:value="onFormChange" />
        </n-form-item>
        <n-form-item label="Secret" required>
          <n-input
            v-model:value="form.secret"
            type="password"
            show-password-on="click"
            placeholder="QQ 开放平台 Secret"
            @update:value="onFormChange"
          />
        </n-form-item>
        <n-form-item label="Intents">
          <n-switch v-model:value="form.intents" @update:value="onFormChange" />
          <n-text depth="3" style="margin-left: 8px">订阅公域消息事件</n-text>
        </n-form-item>
      </n-form>

      <n-alert v-if="testState === 'ok'" type="success" :bordered="false">
        连接成功：{{ botName }}
      </n-alert>
      <n-alert v-else-if="testState === 'fail'" type="error" :bordered="false">
        连接失败：{{ testError }}
      </n-alert>

      <n-space>
        <n-button
          :loading="testState === 'testing'"
          :disabled="!form.appid || !form.secret || saving"
          @click="testConnection"
        >
          测试连接
        </n-button>
        <n-button
          type="primary"
          :loading="saving"
          :disabled="testState !== 'ok'"
          @click="saveAndEnter"
        >
          保存并进入
        </n-button>
      </n-space>
    </n-space>
  </n-card>
  </div>
</template>

<style scoped>
.setup {
  max-width: 720px;
}
</style>
