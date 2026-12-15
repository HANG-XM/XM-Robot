<script setup>
/**
 * 关于页：框架/核心版本信息、运行时长、数据目录与项目链接。
 * 数据来自核心 GET /api/about。
 */
import { computed, onMounted, ref } from "vue";
import { NButton, NCard, NDescriptions, NDescriptionsItem, NSkeleton, NTooltip, useMessage } from "naive-ui";
import AppIcon from "../components/AppIcon.vue";
import PageHeader from "../components/PageHeader.vue";
import { get } from "../api/client";

const message = useMessage();
const about = ref(null);
const loading = ref(true);
const failed = ref(false);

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

/** 字节数 → 人类口径。 */
function sizeText(bytes) {
  if (!bytes) return "—";
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${bytes} B`;
}

/** 启动时刻 → 本地时间文本。 */
const startedAtText = computed(() => {
  const ts = about.value?.started_at;
  if (!ts) return "—";
  return new Date(ts * 1000).toLocaleString("zh-CN");
});

async function load() {
  loading.value = true;
  failed.value = false;
  try {
    about.value = await get("/api/about");
  } catch (e) {
    failed.value = true;
    message.error(`获取版本信息失败：${e.message}`);
  } finally {
    loading.value = false;
  }
}

async function openUserData() {
  const res = await window.qqbot.openUserData();
  if (!res?.ok) message.error(`打开失败：${res?.error || "未知错误"}`);
}

function openRepo() {
  const url = about.value?.repo_url;
  if (!url) return;
  if (window.qqbot?.openExternal) window.qqbot.openExternal(url);
  else window.open(url, "_blank", "noopener");
}

onMounted(load);
</script>

<template>
  <div class="about">
    <page-header eyebrow="System" title="关于与诊断" subtitle="查看框架版本、运行环境和数据位置，排查问题时更高效。">
      <template #actions>
        <n-button size="small" :loading="loading" @click="load">刷新</n-button>
        <n-button size="small" type="primary" @click="openUserData"><template #icon><AppIcon name="folder" :size="15" /></template>打开数据目录</n-button>
        <n-tooltip :disabled="!!about?.repo_url" placement="top">
          <template #trigger>
            <n-button size="small" :disabled="!about?.repo_url" @click="openRepo">项目主页</n-button>
          </template>
          暂未配置仓库地址
        </n-tooltip>
      </template>
    </page-header>

    <n-card v-if="loading" size="small" class="hero"><div class="hero-row"><NSkeleton text :repeat="2" /></div></n-card>
    <n-card v-else-if="failed" size="small" class="hero">
      <div class="hero-row"><div class="hero-texts"><span class="hero-name">版本信息暂时不可用</span><span class="hero-sub">核心接口未响应，请检查连接后重试。</span></div></div>
    </n-card>
    <n-card v-else size="small" class="hero">
      <div class="hero-row">
        <span class="logo-mark">梦</span>
        <div class="hero-texts">
          <span class="hero-name">小梦框架</span>
          <span class="hero-sub">QQ 机器人框架 · 可扩展的消息机器人</span>
        </div>
        <span v-if="about" class="hero-ver">v{{ about.framework_version }}</span>
      </div>
    </n-card>

    <div v-if="about" class="about-grid">
    <n-card size="small" title="运行环境" class="section-gap">
      <n-descriptions label-placement="left" :column="1" bordered size="small">
        <n-descriptions-item label="核心版本">{{ about.core_version }}</n-descriptions-item>
        <n-descriptions-item label="Python 版本">
          {{ about.python_version }}（{{ about.python_impl || "CPython" }}）
        </n-descriptions-item>
        <n-descriptions-item label="botpy 版本">{{ about.botpy_version }}</n-descriptions-item>
        <n-descriptions-item label="操作系统">{{ about.os_info || "—" }}</n-descriptions-item>
        <n-descriptions-item label="当前 Bot">{{ about.sdk_bot_name || "未连接" }}</n-descriptions-item>
        <n-descriptions-item label="启动时间">{{ startedAtText }}</n-descriptions-item>
        <n-descriptions-item label="运行时长">{{ uptimeText }}</n-descriptions-item>
      </n-descriptions>
    </n-card>

    <n-card v-if="about" size="small" title="插件与数据" class="section-gap">
      <n-descriptions label-placement="left" :column="1" bordered size="small">
        <n-descriptions-item label="插件数量">
          {{ about.plugin_count ?? 0 }} 个已加载
          <span v-if="about.plugin_disabled > 0" class="muted-note">
            （{{ about.plugin_disabled }} 个保持禁用）
          </span>
        </n-descriptions-item>
        <n-descriptions-item label="插件目录">
          <span class="path" :title="about.plugins_dir">{{ about.plugins_dir || "—" }}</span>
        </n-descriptions-item>
        <n-descriptions-item label="数据库">{{ sizeText(about.db_size) }}</n-descriptions-item>
        <n-descriptions-item label="数据库路径">
          <span class="path" :title="about.db_path">{{ about.db_path || "—" }}</span>
        </n-descriptions-item>
      </n-descriptions>
    </n-card>
    </div>
  </div>
</template>

<style scoped>
.about {
  width: 100%;
  max-width: 1040px;
}
.about-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: 16px;
  margin-top: 16px;
}
.section-gap { margin-top: 0; }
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
.muted-note {
  color: var(--muted);
  font-size: 12px;
}
/* 路径较长：截断显示，悬停 title 可看全 */
.path {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: bottom;
  font-size: 12px;
  color: var(--muted);
}
@media (max-width: 900px) {
  .about-grid { grid-template-columns: 1fr; }
}
</style>
