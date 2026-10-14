<script setup>
/**
 * 首次运行引导页：config/config.toml 不存在时展示。
 * 流程：填写 appid/secret/intents -> PUT /api/config -> 重启核心（Electron 重 spawn）。
 */
import { ref } from "vue";
import {
  NButton, NCard, NForm, NFormItem, NInput, NSpace, NSwitch, NText, useMessage,
} from "naive-ui";
import { put } from "../api/client";

const message = useMessage();

const form = ref({
  appid: "",
  secret: "",
  intents: true,
});
const saving = ref(false);
const saved = ref(false);
const restarting = ref(false);

async function save() {
  if (!form.value.appid || !form.value.secret) {
    message.warning("请填写 appid 和 secret");
    return;
  }
  saving.value = true;
  try {
    await put("/api/config", {
      appid: form.value.appid,
      secret: form.value.secret,
      intents: form.value.intents,
    });
    saved.value = true;
    message.success("配置已保存，请重启核心使其生效");
  } catch (e) {
    message.error(`保存失败：${e.response?.data?.detail || e.message}`);
  } finally {
    saving.value = false;
  }
}

async function restart() {
  restarting.value = true;
  try {
    await window.qqbot.restartCore();
    message.success("核心重启中，即将刷新界面...");
    // 核心重启后握手信息变化，整体刷新让各 store 重新初始化
    setTimeout(() => window.location.reload(), 2500);
  } catch (e) {
    restarting.value = false;
    message.error(`重启失败：${e.message}`);
  }
}
</script>

<template>
  <n-card title="首次运行引导" style="max-width: 520px; margin: 40px auto">
    <n-space vertical size="large">
      <n-text depth="3">
        尚未检测到配置文件。请填写 QQ 开放平台凭证，保存后重启核心即可开始使用。
      </n-text>
      <n-form label-placement="left" label-width="100">
        <n-form-item label="AppID" required>
          <n-input v-model:value="form.appid" placeholder="QQ 开放平台 AppID" :disabled="saved" />
        </n-form-item>
        <n-form-item label="Secret" required>
          <n-input
            v-model:value="form.secret"
            type="password"
            show-password-on="click"
            placeholder="QQ 开放平台 Secret"
            :disabled="saved"
          />
        </n-form-item>
        <n-form-item label="Intents">
          <n-switch v-model:value="form.intents" :disabled="saved" />
          <n-text depth="3" style="margin-left: 8px">订阅公域消息事件</n-text>
        </n-form-item>
      </n-form>
      <n-space>
        <n-button v-if="!saved" type="primary" :loading="saving" @click="save">保存配置</n-button>
        <n-button v-else type="primary" :loading="restarting" @click="restart">重启核心</n-button>
      </n-space>
    </n-space>
  </n-card>
</template>
