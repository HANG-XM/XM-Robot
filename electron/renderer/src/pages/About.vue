<script setup>
/**
 * 关于页：框架/核心版本信息、运行时长、数据目录与项目链接。
 * 数据来自核心 GET /api/about。
 */
import { computed, onMounted, ref } from "vue";
import { NButton, NCard, NDescriptions, NDescriptionsItem, NTooltip, useMessage } from "naive-ui";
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

    <n-card size="small" class="hero">
      <div class="hero-row">
        <span class="logo-mark">梦</span>
        <div class="hero-texts">
          <span class="hero-name">小梦框架</span>
          <span class="hero-sub">QQ 机器人框架 · 可扩展的消息机器人</span>
        </div>
        <span v-if="about" class="hero-ver">v{{ about.framework_version }}</span>
      </div>
    </n-card>

    <n-card v-if="about" size="small" title="运行环境" class="section-gap">
      <n-descriptions label-placement="left" :column="1" bordered size="small">
        <n-descriptions-item label="核心版本">{{ about.core_version }}</n-descriptions-item>
        <n-descriptions-item label="Python 版本">{{ about.python_version }}</n-descriptions-item>
        <n-descriptions-item label="botpy 版本">{{ about.botpy_version }}</n-descriptions-item>
        <n-descriptions-item label="当前 Bot">{{ about.sdk_bot_name || "未连接" }}</n-descriptions-item>
        <n-descriptions-item label="运行时长">{{ uptimeText }}</n-descriptions-item>
      </n-descriptions>
    </n-card>
  </div>
</template>

<style scoped>
.about {
  max-width: 640px;
}
.section-gap {
  margin-top: 12px;
}
.hero-row {
  display: flex;
  align-items: center;
  gap: 14px;
}
.logo-mark {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  background: var(--brand);
  color: #fff;
  font-size: 19px;
  font-weight: 700;
  display: flex;
  align-items: center;
  justify-content: center;
  flex: none;
}
.hero-texts {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.hero-name {
  font-size: 16px;
  font-weight: 600;
}
.hero-sub {
  font-size: 12px;
  color: var(--muted);
}
.hero-ver {
  margin-left: auto;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--brand);
  padding: 3px 10px;
  border-radius: 999px;
  background: var(--brand-soft);
}
</style>
