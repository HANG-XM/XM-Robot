<script setup>
import { computed, onMounted, ref } from "vue";
import { NAlert, NButton, NCard, NSkeleton, useMessage } from "naive-ui";
import AppIcon from "../components/AppIcon.vue";
import EmptyState from "../components/EmptyState.vue";
import PageHeader from "../components/PageHeader.vue";
import QuotaBar from "../components/QuotaBar.vue";
import StatusCard from "../components/StatusCard.vue";
import { get } from "../api/client";
import { useBotStore } from "../stores/bot";

const emit = defineEmits(["navigate"]);
const message = useMessage();
const bot = useBotStore();
const insights = ref(null);
const insightsLoading = ref(true);
const insightsFailed = ref(false);

const chartData = computed(() => {
  const data = bot.stats.messages_per_minute || [];
  if (!data.length) return null;
  const width = 640;
  const height = 150;
  const pad = 8;
  const max = Math.max(...data.map((item) => item.count), 1);
  const step = (width - pad * 2) / Math.max(data.length - 1, 1);
  const points = data.map((item, index) => [pad + index * step, height - pad - (item.count / max) * (height - pad * 2)]);
  return {
    line: points.map(([x, y]) => `${x},${y}`).join(" "),
    area: `${pad},${height - pad} ${points.map(([x, y]) => `${x},${y}`).join(" ")} ${width - pad},${height - pad}`,
  };
});

const online = computed(() => !!bot.stats.bot_online);
const peakRate = computed(() => (bot.stats.messages_per_minute || []).reduce((max, item) => Math.max(max, item.count), 0));
const trendMax = computed(() => Math.max(...(insights.value?.daily_trend || []).map((item) => item.in + item.out), 1));

function rankWidth(count, rows) {
  return Math.round((count / Math.max(...rows.map((row) => row.count), 1)) * 100);
}

function trendWidths(item) {
  return { in: `${Math.round((item.in / trendMax.value) * 100)}%`, out: `${Math.round((item.out / trendMax.value) * 100)}%` };
}

function shortDate(value) {
  return value.slice(5);
}

async function loadInsights() {
  insightsLoading.value = true;
  insightsFailed.value = false;
  try {
    insights.value = await get("/api/stats/insights");
  } catch {
    insightsFailed.value = true;
    message.error("运行洞察加载失败，可稍后刷新页面重试");
  } finally {
    insightsLoading.value = false;
  }
}

onMounted(loadInsights);
</script>

<template>
  <div class="dashboard">
    <PageHeader eyebrow="Overview" title="仪表盘" subtitle="关键运行指标、消息趋势与插件状态，一屏掌握。" />

    <NAlert v-if="bot.stats.config_load_failed" type="error" title="配置文件需要修复" class="page-notice">
      当前配置未能正常加载。请前往设置页导入合法配置，再重启核心。
      <template #action><NButton size="small" @click="emit('navigate', 'settings')">前往设置</NButton></template>
    </NAlert>

    <section class="hero" :class="online ? 'online' : 'offline'">
      <div class="hero-main">
        <div class="hero-icon"><AppIcon :name="online ? 'bolt' : 'alert'" :size="26" /></div>
        <div class="hero-copy">
          <div class="hero-kicker">{{ online ? "SYSTEM OPERATIONAL" : "SYSTEM STANDBY" }}</div>
          <h2>{{ online ? "机器人正在正常运行" : "机器人当前未在线" }}</h2>
          <p>{{ online ? "消息收发与插件服务已就绪，你可以放心处理其他工作。" : "检查 QQ 连接与核心状态，恢复后即可自动接收消息。" }}</p>
        </div>
      </div>
      <div class="hero-actions">
        <NButton size="small" @click="emit('navigate', 'messages')"><template #icon><AppIcon name="messages" :size="15" /></template>查看消息</NButton>
        <NButton size="small" type="primary" ghost @click="emit('navigate', 'plugins')"><template #icon><AppIcon name="plugins" :size="15" /></template>管理插件</NButton>
      </div>
    </section>

    <section class="stat-grid" aria-label="关键指标">
      <StatusCard icon="chip" :tint="online ? 'success' : 'error'" title="Bot 状态" :value="online ? '在线' : '离线'" :type="online ? 'success' : 'error'" hint="QQ 连接" />
      <StatusCard icon="bolt" title="最近一分钟消息" :value="bot.stats.last_minute_messages" hint="实时" />
      <StatusCard icon="plane" title="今日主动消息" :value="bot.stats.today_active_messages" hint="条" />
      <StatusCard icon="plugins" title="已加载插件" :value="bot.stats.plugin_count" hint="个" />
    </section>

    <section class="primary-grid">
      <NCard title="最近 1 小时消息量" size="small" class="chart-card">
        <template #header-extra><span class="card-caption">按分钟统计</span></template>
        <div v-if="chartData" class="chart-wrap">
          <svg viewBox="0 0 640 150" preserveAspectRatio="none" class="chart" role="img" aria-label="最近一小时消息量趋势">
            <defs>
              <linearGradient id="chartFill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stop-color="var(--brand)" stop-opacity="0.28" />
                <stop offset="100%" stop-color="var(--brand)" stop-opacity="0" />
              </linearGradient>
            </defs>
            <line v-for="y in [30, 65, 100, 135]" :key="y" :x1="0" :y1="y" :x2="640" :y2="y" stroke="var(--border)" stroke-dasharray="4 6" />
            <polygon :points="chartData.area" fill="url(#chartFill)" />
            <polyline :points="chartData.line" fill="none" stroke="var(--brand)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          <div class="chart-axis"><span>60 分钟前</span><span>现在</span></div>
        </div>
        <EmptyState v-else icon="bolt" text="暂无消息数据" sub="机器人收到消息后，这里会出现实时趋势。" />
      </NCard>

      <div class="side-stack">
        <NCard title="主动消息额度" size="small">
          <QuotaBar :used="bot.stats.today_active_messages" :limit="bot.stats.active_quota_limit" />
        </NCard>
        <NCard title="消息速率" size="small">
          <div class="rate-row"><strong>{{ bot.stats.last_minute_messages }}</strong><span>条 / 分钟</span></div>
          <div class="rate-foot"><span>近 1 小时峰值</span><b>{{ peakRate }} 条/分</b></div>
        </NCard>
      </div>
    </section>

    <div class="section-heading">
      <div><h3>数据洞察</h3><p>来自持久化消息与命令记录，重启后仍会保留。</p></div>
      <span class="range-chip">近 14 天</span>
    </div>

    <div v-if="insightsLoading" class="insights-grid"><NCard v-for="n in 4" :key="n" size="small"><NSkeleton text :repeat="4" /></NCard></div>
    <NAlert v-else-if="insightsFailed" type="warning" title="暂时无法加载数据洞察" class="page-notice">运行指标不受影响，请稍后刷新重试。</NAlert>
    <section v-else class="insights-grid">
      <NCard title="消息收发趋势" size="small" class="trend-card">
        <div v-if="insights?.daily_trend?.length" class="trend-list">
          <div v-for="item in insights.daily_trend" :key="item.date" class="trend-row">
            <span class="trend-date">{{ shortDate(item.date) }}</span>
            <div class="trend-track"><i class="trend-in" :style="{ width: trendWidths(item).in }" /><i class="trend-out" :style="{ width: trendWidths(item).out }" /></div>
            <span class="bar-num">{{ item.in + item.out }}</span>
          </div>
        </div>
        <EmptyState v-else icon="messages" text="暂无历史消息趋势" />
        <div class="legend"><span><i class="dot-in" />收到</span><span><i class="dot-out" />发出</span></div>
      </NCard>

      <NCard title="活跃群 Top 10" size="small">
        <div v-if="insights?.top_groups?.length" class="rank-list">
          <div v-for="(item, index) in insights.top_groups" :key="item.group_openid" class="bar-row">
            <span class="rank-index">{{ String(index + 1).padStart(2, "0") }}</span>
            <span class="bar-label" :title="item.group_openid">{{ item.group_openid }}</span>
            <div class="bar-track"><i class="bar-fill" :style="{ width: rankWidth(item.count, insights.top_groups) + '%' }" /></div>
            <span class="bar-num">{{ item.count }}</span>
          </div>
        </div>
        <EmptyState v-else icon="messages" text="近 7 天没有群消息" />
      </NCard>

      <NCard title="活跃用户 Top 10" size="small">
        <div v-if="insights?.top_users?.length" class="rank-list">
          <div v-for="(item, index) in insights.top_users" :key="item.user_openid" class="bar-row">
            <span class="rank-index">{{ String(index + 1).padStart(2, "0") }}</span>
            <span class="bar-label" :title="item.user_openid">{{ item.user_openid }}</span>
            <div class="bar-track"><i class="bar-fill" :style="{ width: rankWidth(item.count, insights.top_users) + '%' }" /></div>
            <span class="bar-num">{{ item.count }}</span>
          </div>
        </div>
        <EmptyState v-else icon="messages" text="近 7 天没有用户消息" />
      </NCard>

      <NCard title="热门命令 Top 10" size="small">
        <div v-if="insights?.command_top?.length" class="rank-list">
          <div v-for="(item, index) in insights.command_top" :key="item.plugin + item.command" class="bar-row">
            <span class="rank-index">{{ String(index + 1).padStart(2, "0") }}</span>
            <span class="bar-label command" :title="`/${item.command}（${item.plugin}）`">/{{ item.command }}</span>
            <div class="bar-track"><i class="bar-fill" :style="{ width: rankWidth(item.count, insights.command_top) + '%' }" /></div>
            <span class="bar-num">{{ item.count }}</span>
          </div>
        </div>
        <EmptyState v-else icon="bolt" text="还没有命令被使用" sub="插件命令触发后会自动统计。" />
      </NCard>
    </section>
  </div>
</template>

<style scoped>
.hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 22px;
  padding: 22px 24px;
  margin-bottom: 18px;
  overflow: hidden;
  border: 1px solid color-mix(in srgb, var(--success) 20%, var(--border));
  border-radius: 16px;
  background: linear-gradient(115deg, var(--success-soft), var(--surface) 62%);
}
.hero.offline { border-color: color-mix(in srgb, var(--warning) 22%, var(--border)); background: linear-gradient(115deg, var(--warning-soft), var(--surface) 62%); }
.hero-main { display: flex; min-width: 0; align-items: center; gap: 16px; }
.hero-icon { display: flex; width: 50px; height: 50px; flex: none; align-items: center; justify-content: center; border-radius: 15px; background: var(--success-soft); color: var(--success); }
.offline .hero-icon { background: var(--warning-soft); color: var(--warning); }
.hero-kicker { margin-bottom: 4px; color: var(--success); font-size: 9px; font-weight: 700; letter-spacing: 1.4px; }
.offline .hero-kicker { color: var(--warning); }
.hero h2 { margin: 0; color: var(--text-1); font-size: 18px; font-weight: 700; }
.hero p { margin: 5px 0 0; color: var(--text-2); font-size: 12px; line-height: 1.6; }
.hero-actions { display: flex; flex: none; gap: 8px; }
.stat-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
.primary-grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(250px, 0.9fr); gap: 14px; margin-top: 18px; }
.side-stack { display: grid; gap: 14px; }
.card-caption { color: var(--muted); font-size: 11px; font-weight: 400; }
.chart-wrap { padding-top: 6px; }
.chart { display: block; width: 100%; height: 170px; overflow: visible; }
.chart-axis { display: flex; justify-content: space-between; padding: 4px 7px 0; color: var(--muted-2); font-size: 10px; }
.rate-row { display: flex; align-items: baseline; gap: 7px; }
.rate-row strong { font-size: 30px; font-variant-numeric: tabular-nums; letter-spacing: -1px; }
.rate-row span { color: var(--muted); font-size: 12px; }
.rate-foot { display: flex; justify-content: space-between; padding-top: 12px; margin-top: 10px; border-top: 1px solid var(--border); color: var(--muted); font-size: 11.5px; }
.rate-foot b { color: var(--text-2); font-weight: 600; }
.section-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; margin: 28px 2px 13px; }
.section-heading h3 { margin: 0; color: var(--text-1); font-size: 16px; }
.section-heading p { margin: 4px 0 0; color: var(--muted); font-size: 11.5px; }
.range-chip { padding: 4px 9px; border: 1px solid var(--border); border-radius: 999px; background: var(--surface); color: var(--muted); font-size: 10.5px; }
.insights-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 14px; }
.trend-card { grid-column: 1 / -1; }
.trend-list { display: flex; flex-direction: column; gap: 7px; }
.trend-row, .bar-row { display: flex; align-items: center; gap: 10px; font-size: 12px; }
.trend-date { width: 38px; flex: none; color: var(--muted); font-variant-numeric: tabular-nums; }
.trend-track { display: flex; height: 11px; flex: 1; gap: 2px; overflow: hidden; border-radius: 4px; background: var(--surface-soft); }
.trend-track i { display: block; min-width: 0; height: 100%; }
.trend-in { background: var(--brand); }
.trend-out { background: var(--warning); }
.bar-num { width: 38px; flex: none; color: var(--muted); font-variant-numeric: tabular-nums; text-align: right; }
.legend { display: flex; gap: 16px; margin-top: 14px; color: var(--muted); font-size: 11px; }
.legend span { display: inline-flex; align-items: center; gap: 5px; }
.legend i { width: 7px; height: 7px; border-radius: 2px; }
.dot-in { background: var(--brand); }
.dot-out { background: var(--warning); }
.rank-list { display: flex; flex-direction: column; gap: 11px; }
.rank-index { width: 18px; flex: none; color: var(--muted-2); font-size: 10px; font-variant-numeric: tabular-nums; }
.bar-label { width: 100px; flex: none; overflow: hidden; color: var(--text-2); text-overflow: ellipsis; white-space: nowrap; }
.bar-label.command { color: var(--brand); font-family: var(--font-mono); }
.bar-track { height: 7px; flex: 1; overflow: hidden; border-radius: 999px; background: var(--surface-soft); }
.bar-fill { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg, var(--brand), var(--brand-hover)); }
@media (max-width: 1180px) { .stat-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .insights-grid { grid-template-columns: 1fr 1fr; } .trend-card { grid-column: 1 / -1; } }
@media (max-width: 860px) { .hero { align-items: flex-start; flex-direction: column; } .primary-grid, .insights-grid { grid-template-columns: 1fr; } .trend-card { grid-column: auto; } }
</style>
