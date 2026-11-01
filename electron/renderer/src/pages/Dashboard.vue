<script setup>
import { computed, onMounted, ref } from "vue";
import { NAlert, NCard } from "naive-ui";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
import StatusCard from "../components/StatusCard.vue";
import QuotaBar from "../components/QuotaBar.vue";
import { get } from "../api/client";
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

// ---------- 落库洞察（/api/stats/insights，纯 CSS 水平条形图） ----------

const insights = ref(null);

onMounted(() => {
  get("/api/stats/insights")
    .then((d) => (insights.value = d))
    .catch(() => {});
});

/** 榜单条宽百分比（以榜首为 100%）。 */
function rankWidth(count, rows) {
  const max = Math.max(...rows.map((r) => r.count), 1);
  return Math.round((count / max) * 100);
}

/** 趋势行内 in/out 两段的宽度（以峰值日总量为 100%）。 */
function trendWidths(t) {
  const rows = insights.value?.daily_trend || [];
  const max = Math.max(...rows.map((x) => x.in + x.out), 1);
  const total = max;
  return {
    in: `${Math.round((t.in / total) * 100)}%`,
    out: `${Math.round((t.out / total) * 100)}%`,
  };
}

/** 11-01 样式的短日期。 */
function shortDate(iso) {
  return iso.slice(5);
}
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

    <!-- 落库洞察：重启不清零（与上方内存统计互补） -->
    <div v-if="insights" class="insights-grid">
      <n-card title="近 14 天消息趋势" size="small" class="trend-card">
        <div class="trend-list">
          <div v-for="t in insights.daily_trend" :key="t.date" class="trend-row">
            <span class="trend-date">{{ shortDate(t.date) }}</span>
            <div class="trend-track">
              <div class="trend-in" :style="{ width: trendWidths(t).in }" />
              <div class="trend-out" :style="{ width: trendWidths(t).out }" />
            </div>
            <span class="bar-num">{{ t.in + t.out }}</span>
          </div>
        </div>
        <div class="legend">
          <span class="legend-item"><i class="dot dot-in" />收到</span>
          <span class="legend-item"><i class="dot dot-out" />发出</span>
        </div>
      </n-card>

      <n-card title="近 7 天活跃群 Top10" size="small">
        <div v-if="insights.top_groups.length" class="rank-list">
          <div v-for="g in insights.top_groups" :key="g.group_openid" class="bar-row">
            <span class="bar-label" :title="g.group_openid">{{ g.group_openid }}</span>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: rankWidth(g.count, insights.top_groups) + '%' }" />
            </div>
            <span class="bar-num">{{ g.count }}</span>
          </div>
        </div>
        <empty-state v-else text="近 7 天没有群消息" />
      </n-card>

      <n-card title="近 7 天活跃用户 Top10" size="small">
        <div v-if="insights.top_users.length" class="rank-list">
          <div v-for="u in insights.top_users" :key="u.user_openid" class="bar-row">
            <span class="bar-label" :title="u.user_openid">{{ u.user_openid }}</span>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: rankWidth(u.count, insights.top_users) + '%' }" />
            </div>
            <span class="bar-num">{{ u.count }}</span>
          </div>
        </div>
        <empty-state v-else text="近 7 天没有用户消息" />
      </n-card>

      <n-card title="命令使用 Top10" size="small">
        <div v-if="insights.command_top.length" class="rank-list">
          <div v-for="c in insights.command_top" :key="c.plugin + c.command" class="bar-row">
            <span class="bar-label" :title="`/${c.command}（${c.plugin}）`">/{{ c.command }}</span>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: rankWidth(c.count, insights.command_top) + '%' }" />
            </div>
            <span class="bar-num">{{ c.count }}</span>
          </div>
        </div>
        <empty-state v-else text="还没有命令被使用" sub="插件命令被触发后会计数" />
      </n-card>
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

/* ---------- 落库洞察 ---------- */
.insights-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin-top: 12px;
}
@media (max-width: 1080px) {
  .insights-grid {
    grid-template-columns: 1fr;
  }
}
.trend-card {
  grid-column: 1 / -1;
}

/* 榜单水平条：名称 | 条 | 数字 */
.rank-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.bar-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
}
.bar-label {
  width: 120px;
  flex: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-1, inherit);
}
.bar-track {
  flex: 1;
  height: 10px;
  border-radius: 999px;
  background: var(--surface-soft, rgba(128, 128, 128, 0.12));
  overflow: hidden;
}
.bar-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--brand);
  opacity: 0.85;
}
.bar-num {
  width: 44px;
  flex: none;
  text-align: right;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}

/* 趋势行：日期 | in/out 两段条 | 总数 */
.trend-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.trend-row {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
}
.trend-date {
  width: 44px;
  flex: none;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
}
.trend-track {
  flex: 1;
  display: flex;
  gap: 1px;
  height: 12px;
}
.trend-in {
  background: var(--brand);
  border-radius: 3px;
  min-width: 0;
}
.trend-out {
  background: #e6913c;
  border-radius: 3px;
  min-width: 0;
}
.legend {
  display: flex;
  gap: 16px;
  margin-top: 10px;
  font-size: 11.5px;
  color: var(--muted);
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 2px;
  display: inline-block;
}
.dot-in {
  background: var(--brand);
}
.dot-out {
  background: #e6913c;
}
</style>
