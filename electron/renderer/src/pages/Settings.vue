<script setup>
import { onMounted, ref } from "vue";
import { NButton, NCard, NForm, NFormItem, NInput, NSelect, NSwitch, useMessage } from "naive-ui";
import { get, put } from "../api/client";

const message = useMessage();
const loading = ref(false);
const form = ref({
  appid: "",
  secret: "",
  intents: true,
  command_prefix: "/",
  superusers: "",
  db_path: "data/bot.db",
  log_level: "INFO",
});

const levelOptions = ["DEBUG", "INFO", "WARNING", "ERROR"].map((v) => ({ label: v, value: v }));

onMounted(async () => {
  const cfg = await get("/api/config");
  form.value.appid = cfg.appid || "";
  form.value.intents = cfg.intents ?? true;
  form.value.command_prefix = cfg.command_prefix || "/";
  form.value.superusers = (cfg.superusers || []).join(", ");
  form.value.db_path = cfg.db_path || "data/bot.db";
  form.value.log_level = cfg.log_level || "INFO";
});

async function save() {
  loading.value = true;
  try {
    const body = {
      appid: form.value.appid,
      intents: form.value.intents,
      command_prefix: form.value.command_prefix,
      superusers: form.value.superusers
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      db_path: form.value.db_path,
      log_level: form.value.log_level,
    };
    if (form.value.secret) body.secret = form.value.secret;
    await put("/api/config", body);
    message.success("配置已保存，重启核心后生效");
    form.value.secret = "";
  } catch (e) {
    message.error(`保存失败：${e.response?.data?.detail || e.message}`);
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <n-card title="核心配置" size="small" style="max-width: 560px">
    <n-form label-placement="left" label-width="110">
      <n-form-item label="AppID"><n-input v-model:value="form.appid" /></n-form-item>
      <n-form-item label="Secret">
        <n-input v-model:value="form.secret" type="password" show-password-on="click" placeholder="留空则不修改" />
      </n-form-item>
      <n-form-item label="订阅事件"><n-switch v-model:value="form.intents" /></n-form-item>
      <n-form-item label="命令前缀"><n-input v-model:value="form.command_prefix" /></n-form-item>
      <n-form-item label="超级用户">
        <n-input v-model:value="form.superusers" placeholder="openid 列表，英文逗号分隔" />
      </n-form-item>
      <n-form-item label="数据库路径"><n-input v-model:value="form.db_path" /></n-form-item>
      <n-form-item label="日志级别"><n-select v-model:value="form.log_level" :options="levelOptions" /></n-form-item>
      <n-form-item>
        <n-button type="primary" :loading="loading" @click="save">保存</n-button>
      </n-form-item>
    </n-form>
  </n-card>
</template>
