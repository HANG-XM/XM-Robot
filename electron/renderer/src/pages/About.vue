<script setup>
/**
 * 关于页：框架/核心版本信息、运行时长、数据目录与项目链接。
 * 数据来自核心 GET /api/about。
 */
import { computed, onMounted, ref } from "vue";
import { NButton, NDescriptions, NDescriptionsItem, NTooltip, useMessage } from "naive-ui";
import PageHeader from "../components/PageHeader.vue";
import { get } from "../api/client";

const message = useMessage();
const about = ref(null);

/** 秒数 → "X 天 X 小时 X 分"。 */
const uptimeText = computed(() => {
  const s = Math.floor(about.value?.uptime || 0);
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return `${d} 天 ${h} 小时 ${m} 分`;
  if (h > 0) return `${h} 小时 ${m} 分`;
  return `${m} 分`;
});

async function load() {
  try {
    about.value = await get("/api/about");
  } catch (e) {
    message.error(`获取版本信息失败：${e.message}`);
  }
}

async function openUserData() {
  const res = await window.qqbot.openUserData();
  if (!res?.ok) message.error(`打开失败：${res?.error || "未知错误"}`);
}

function openRepo() {
  if (about.value?.repo_url) window.open(about.value.repo_url, "_blank");
}

function checkUpdate() {
  message.info("暂未实现");
}

onMounted(load);
</script>

<template>
  <div class="about">
    <page-header title="关于" subtitle="版本信息与项目链接">
      <template #actions>
        <n-button size="small" @click="openUserData">打开数据目录</n-button>
        <n-tooltip :disabled="!!about?.repo_url" placement="top">
          <template #trigger>
            <n-button size="small" :disabled="!about?.repo_url" @click="openRepo">项目主页</n-button>
          </template>
          暂未配置仓库地址
        </n-tooltip>
        <n-button size="small" @click="checkUpdate">检查更新</n-button>
      </template>
    </page-header>

    <n-descriptions v-if="about" label-placement="left" :column="1" bordered size="small">
      <n-descriptions-item label="框架版本">{{ about.framework_version }}</n-descriptions-item>
      <n-descriptions-item label="核心版本">{{ about.core_version }}</n-descriptions-item>
      <n-descriptions-item label="Python 版本">{{ about.python_version }}</n-descriptions-item>
      <n-descriptions-item label="botpy 版本">{{ about.botpy_version }}</n-descriptions-item>
      <n-descriptions-item label="当前 Bot">{{ about.sdk_bot_name || "未连接" }}</n-descriptions-item>
      <n-descriptions-item label="运行时长">{{ uptimeText }}</n-descriptions-item>
    </n-descriptions>
  </div>
</template>

<style scoped>
.about {
  max-width: 640px;
}
</style>
