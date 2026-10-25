<script setup>
import { computed } from "vue";
import { NAlert, NCard } from "naive-ui";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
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

/** 近 1 小时消息峰值（条/分），纯展示统计 */
const peakRate = computed(() => {
  const data = bot.stats.messages_per_minute || [];
  return data.reduce((m, x) => Math.max(m, x.count), 0);
});
</script>

<template>
  <div class="dashboard">
    <page-header title="仪表盘" subtitle="机器人运行状态一览" />

    <n-alert v-if="bot.stats.config_load_failed" type="error" title="配置文件损坏" style="margin-bottom: 16px">
      配置文件损坏，请通过 设置 → 配置管理 → 导入配置 修复
    </n-alert>

    <div class="stat-grid">
      <status-card
        icon="chip"
        :tint="bot.stats.bot_online ? 'success' : 'error'"
        title="Bot 状态"
        :value="botStatus"
        :type="botStatusType"
      />
      <status-card icon="bolt" title="最近一分钟消息" :value="bot.stats.last_minute_messages" />
      <status-card icon="plane" title="今日主动消息" :value="bot.stats.today_active_messages" />
      <status-card icon="puzzle" title="插件数" :value="bot.stats.plugin_count" />
    </div>

    <div class="bottom-grid">
      <n-card title="最近 1 小时消息量" size="small">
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
        <empty-state v-else text="暂无消息数据" sub="机器人收到消息后，这里会出现曲线" />
      </n-card>

      <div class="side-col">
        <n-card title="主动消息额度" size="small">
          <quota-bar :used="bot.stats.today_active_messages" :limit="bot.stats.active_quota_limit" />
        </n-card>
        <n-card title="消息速率" size="small">
          <div class="rate-row">
            <span class="rate-num">{{ bot.stats.last_minute_messages }}</span>
            <span class="rate-label">条 / 最近一分钟</span>
          </div>
          <div class="rate-sub">近 1 小时峰值 {{ peakRate }} 条/分</div>
        </n-card>
      </div>
    </div>
  </div>
</template>

<style scoped>
/* 大数字卡片行：自适应网格，窗口缩放自动换行 */
.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: 12px;
}
/* 图表 + 右列 双栏：宽屏 2:1，窄屏自动叠放 */
.bottom-grid {
  display: grid;
  grid-template-columns: minmax(0, 2fr) minmax(260px, 1fr);
  gap: 12px;
  margin-top: 12px;
}
@media (max-width: 1080px) {
  .bottom-grid {
    grid-template-columns: 1fr;
  }
}
.side-col {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.chart {
  width: 100%;
  height: 120px;
  display: block;
}
.rate-row {
  display: flex;
  align-items: baseline;
  gap: 6px;
}
.rate-num {
  font-size: 22px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.rate-label {
  font-size: 12px;
  color: var(--muted);
}
.rate-sub {
  margin-top: 6px;
  font-size: 12px;
  color: var(--muted);
}
</style>
