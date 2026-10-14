<script setup>
import { computed } from "vue";
import { NAlert, NGrid, NGridItem, NCard } from "naive-ui";
import StatusCard from "../components/StatusCard.vue";
import QuotaBar from "../components/QuotaBar.vue";
import { useBotStore } from "../stores/bot";

const bot = useBotStore();

// 最近 1 小时消息量折线图（SVG 折线，无图表库依赖）
const chartPoints = computed(() => {
  const data = bot.stats.messages_per_minute || [];
  if (!data.length) return "";
  const W = 600, H = 120, PAD = 4;
  const max = Math.max(...data.map((d) => d.count), 1);
  const stepX = (W - PAD * 2) / Math.max(data.length - 1, 1);
  return data
    .map((d, i) => `${PAD + i * stepX},${H - PAD - (d.count / max) * (H - PAD * 2)}`)
    .join(" ");
});

const botStatus = computed(() => (bot.stats.bot_online ? "在线" : "离线"));
const botStatusType = computed(() => (bot.stats.bot_online ? "success" : "error"));
</script>

<template>
  <div>
    <n-alert v-if="bot.stats.config_load_failed" type="error" title="配置文件损坏" style="margin-bottom: 12px">
      配置文件损坏，请通过 设置 → 配置管理 → 导入配置 修复
    </n-alert>

    <n-grid :cols="4" :x-gap="12" :y-gap="12">
      <n-grid-item><status-card title="Bot 状态" :value="botStatus" :type="botStatusType" /></n-grid-item>
      <n-grid-item><status-card title="最近一分钟消息" :value="bot.stats.last_minute_messages" /></n-grid-item>
      <n-grid-item><status-card title="今日主动消息" :value="bot.stats.today_active_messages" /></n-grid-item>
      <n-grid-item><status-card title="插件数" :value="bot.stats.plugin_count" /></n-grid-item>
    </n-grid>

    <n-card title="最近 1 小时消息量" size="small" style="margin-top: 12px">
      <svg v-if="chartPoints" viewBox="0 0 600 120" style="width: 100%; height: 120px">
        <polyline :points="chartPoints" fill="none" stroke="#18a058" stroke-width="2" />
      </svg>
      <div v-else style="opacity: 0.5; padding: 24px; text-align: center">暂无消息数据</div>
    </n-card>

    <n-card size="small" style="margin-top: 12px">
      <quota-bar :used="bot.stats.today_active_messages" :limit="bot.stats.active_quota_limit" />
    </n-card>
  </div>
</template>
