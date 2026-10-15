<script setup>
import { computed } from "vue";
import { NAlert, NGrid, NGridItem, NCard } from "naive-ui";
import StatusCard from "../components/StatusCard.vue";
import QuotaBar from "../components/QuotaBar.vue";
import { useBotStore } from "../stores/bot";

const bot = useBotStore();

// 最近 1 小时消息量折线图（SVG，无图表库依赖）
// 面积填充 + 圆滑折线，比原来的单条折线更有"体积感"
const chartData = computed(() => {
  const data = bot.stats.messages_per_minute || [];
  if (!data.length) return null;
  const W = 600, H = 120, PAD = 6;
  const max = Math.max(...data.map((d) => d.count), 1);
  const stepX = (W - PAD * 2) / Math.max(data.length - 1, 1);
  const pts = data.map((d, i) => [
    PAD + i * stepX,
    H - PAD - (d.count / max) * (H - PAD * 2),
  ]);
  return {
    line: pts.map(([x, y]) => `${x},${y}`).join(" "),
    area: `${PAD},${H - PAD} ${pts.map(([x, y]) => `${x},${y}`).join(" ")} ${W - PAD},${H - PAD}`,
  };
});

const botStatus = computed(() => (bot.stats.bot_online ? "在线" : "离线"));
const botStatusType = computed(() => (bot.stats.bot_online ? "success" : "error"));
</script>

<template>
  <div class="dashboard">
    <n-alert v-if="bot.stats.config_load_failed" type="error" title="配置文件损坏" style="margin-bottom: 16px">
      配置文件损坏，请通过 设置 → 配置管理 → 导入配置 修复
    </n-alert>

    <n-grid :cols="4" :x-gap="16" :y-gap="16">
      <n-grid-item><status-card title="Bot 状态" :value="botStatus" :type="botStatusType" /></n-grid-item>
      <n-grid-item><status-card title="最近一分钟消息" :value="bot.stats.last_minute_messages" /></n-grid-item>
      <n-grid-item><status-card title="今日主动消息" :value="bot.stats.today_active_messages" /></n-grid-item>
      <n-grid-item><status-card title="插件数" :value="bot.stats.plugin_count" /></n-grid-item>
    </n-grid>

    <n-card title="最近 1 小时消息量" size="small" class="chart-card">
      <svg v-if="chartData" viewBox="0 0 600 120" preserveAspectRatio="none" class="chart">
        <defs>
          <linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--brand)" stop-opacity="0.28" />
            <stop offset="100%" stop-color="var(--brand)" stop-opacity="0" />
          </linearGradient>
        </defs>
        <polygon :points="chartData.area" fill="url(#chartFill)" />
        <polyline
          :points="chartData.line"
          fill="none"
          stroke="var(--brand)"
          stroke-width="2.5"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
      <div v-else class="empty">暂无消息数据</div>
    </n-card>

    <n-card size="small" class="quota-card">
      <quota-bar :used="bot.stats.today_active_messages" :limit="bot.stats.active_quota_limit" />
    </n-card>
  </div>
</template>

<style scoped>
.chart-card {
  margin-top: 16px;
}
.chart {
  width: 100%;
  height: 120px;
  display: block;
}
.empty {
  opacity: 0.45;
  padding: 28px;
  text-align: center;
  font-size: 13px;
}
.quota-card {
  margin-top: 16px;
}
</style>
