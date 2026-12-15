<script setup>
import { reactive, ref } from "vue";
import { NAlert, NButton, NCard, NForm, NFormItem, NInput, NSteps, NStep, NSpace, NText, useMessage } from "naive-ui";
import AppIcon from "../components/AppIcon.vue";
import PageHeader from "../components/PageHeader.vue";
import { post, put } from "../api/client";

const emit = defineEmits(["setup-done"]);
const message = useMessage();
const form = reactive({ appid: "", secret: "" });
const testState = ref("idle");
const botName = ref("");
const testError = ref("");
const saving = ref(false);
const currentStep = ref(0);

function onFormChange() {
  testState.value = "idle";
  botName.value = "";
  testError.value = "";
  currentStep.value = form.appid && form.secret ? 1 : 0;
}

async function testConnection() {
  testState.value = "testing";
  testError.value = "";
  try {
    const res = await post("/api/test-connection", { appid: form.appid, secret: form.secret });
    if (res?.ok) {
      testState.value = "ok";
      botName.value = res.bot_name || "";
      currentStep.value = 2;
    } else {
      testState.value = "fail";
      testError.value = res?.error || "连接失败";
    }
  } catch (e) {
    testState.value = "fail";
    testError.value = e.response?.data?.detail || e.message;
  }
}

async function saveAndEnter() {
  saving.value = true;
  try {
    await put("/api/config", { appid: form.appid, secret: form.secret });
    const res = await window.qqbot.restartCore();
    if (!res?.ok) {
      message.error(`重启失败：${res?.error || "未知错误"}`);
      return;
    }
    message.success("核心已重启，欢迎使用小梦框架");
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
    <PageHeader eyebrow="Welcome" title="欢迎使用小梦框架" subtitle="只需完成一次 QQ 机器人接入，即可开始管理消息与插件。" />
    <div class="setup-layout">
      <NCard size="small" class="intro-card">
        <div class="intro-icon"><AppIcon name="bolt" :size="30" /></div>
        <h2>让你的 QQ 机器人<br />正式上线</h2>
        <p>接入过程约需 2 分钟。凭证只保存在本机数据目录，不会上传到第三方服务。</p>
        <NSteps vertical :current="currentStep" size="small" class="setup-steps">
          <NStep title="填写开放平台凭证" description="准备 AppID 与 Secret" />
          <NStep title="测试机器人连接" description="确认凭证有效且机器人可用" />
          <NStep title="保存并进入工作台" description="自动重启核心并加载配置" />
        </NSteps>
      </NCard>

      <NCard size="small" class="form-card">
        <template #header><div class="form-head"><span>机器人连接设置</span><span class="secure-chip">本机保存</span></div></template>
        <NText depth="3" class="form-intro">尚未检测到配置文件。请填写 QQ 开放平台凭证，测试通过后即可保存。</NText>
        <NForm label-placement="top" class="setup-form">
          <NFormItem label="AppID" required>
            <NInput v-model:value="form.appid" placeholder="输入 QQ 开放平台 AppID" size="large" @update:value="onFormChange" />
          </NFormItem>
          <NFormItem label="Secret" required>
            <NInput v-model:value="form.secret" type="password" show-password-on="click" placeholder="输入 QQ 开放平台 Secret" size="large" @update:value="onFormChange" />
          </NFormItem>
        </NForm>

        <NAlert v-if="testState === 'ok'" type="success" :bordered="false" class="connection-result">
          <template #header><span class="result-title"><AppIcon name="check" :size="16" />连接成功</span></template>
          已识别机器人：<strong>{{ botName || "名称待同步" }}</strong>
        </NAlert>
        <NAlert v-else-if="testState === 'fail'" type="error" :bordered="false" class="connection-result">
          <template #header><span class="result-title"><AppIcon name="alert" :size="16" />连接失败</span></template>
          {{ testError }}
        </NAlert>

        <NSpace class="form-actions">
          <NButton size="large" :loading="testState === 'testing'" :disabled="!form.appid || !form.secret || saving" @click="testConnection">测试连接</NButton>
          <NButton size="large" type="primary" :loading="saving" :disabled="testState !== 'ok'" @click="saveAndEnter">保存并进入工作台</NButton>
        </NSpace>
      </NCard>
    </div>
  </div>
</template>

<style scoped>
.setup { max-width: 1040px; }
.setup-layout { display: grid; grid-template-columns: minmax(280px, 0.8fr) minmax(380px, 1.2fr); gap: 18px; margin-top: 28px; }
.intro-card { position: relative; overflow: hidden; background: linear-gradient(150deg, var(--brand-soft), var(--surface) 58%); }
.intro-card::after { position: absolute; right: -40px; bottom: -50px; width: 180px; height: 180px; border: 28px solid var(--brand-soft); border-radius: 50%; content: ""; opacity: 0.5; }
.intro-icon { display: flex; width: 56px; height: 56px; align-items: center; justify-content: center; margin-bottom: 20px; border-radius: 17px; background: var(--brand); box-shadow: 0 10px 24px var(--brand-soft); color: #fff; }
.intro-card h2 { position: relative; z-index: 1; margin: 0; font-size: 23px; line-height: 1.5; letter-spacing: -0.5px; }
.intro-card p { position: relative; z-index: 1; margin: 12px 0 24px; color: var(--text-2); font-size: 12.5px; line-height: 1.8; }
.setup-steps { position: relative; z-index: 1; }
.form-card { padding: 8px; }
.form-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.secure-chip { padding: 3px 8px; border-radius: 999px; background: var(--success-soft); color: var(--success); font-size: 10px; font-weight: 500; }
.form-intro { display: block; margin-bottom: 22px; font-size: 12.5px; line-height: 1.7; }
.setup-form :deep(.n-form-item-label) { font-weight: 600; }
.connection-result { margin-top: 6px; }
.result-title { display: inline-flex; align-items: center; gap: 6px; font-weight: 600; }
.form-actions { margin-top: 24px; }
@media (max-width: 820px) { .setup-layout { grid-template-columns: 1fr; } }
</style>
