<template>
  <section class="dashboard-view">
    <header class="dashboard-heading">
      <div>
        <p class="dashboard-kicker">WORKSPACE</p>
        <h1>运营总览</h1>
        <p>实时掌握平台增长、生成服务与商业表现</p>
      </div>
      <div class="dashboard-actions">
        <button class="dashboard-btn" type="button" :disabled="loading" @click="load">
          <Refresh :class="{ spinning: loading }" />
          刷新数据
        </button>
        <button class="dashboard-btn is-primary" type="button" :disabled="!summary" @click="exportReport">
          <Download />
          导出报表
        </button>
      </div>
    </header>

    <div v-if="error" class="dashboard-notice">
      <WarningFilled />
      <span>{{ error }}</span>
      <button type="button" @click="load">重新加载</button>
    </div>

    <section class="metric-grid" :aria-busy="loading">
      <article v-for="metric in metrics" :key="metric.label" class="metric-card">
        <span class="metric-icon" :class="metric.tone"><component :is="metric.icon" /></span>
        <div class="metric-copy">
          <span>{{ metric.label }}</span>
          <strong>{{ metric.value }}</strong>
          <small>{{ metric.caption }}</small>
        </div>
      </article>
    </section>

    <section class="dashboard-grid">
      <article class="dashboard-card trend-card">
        <header class="card-heading">
          <div>
            <h2>业务趋势</h2>
            <p>近 7 天平台核心数据</p>
          </div>
          <nav class="segment-control" aria-label="趋势指标">
            <button
              v-for="tab in trendTabs"
              :key="tab.key"
              type="button"
              :class="{ active: activeTrend === tab.key }"
              @click="activeTrend = tab.key"
            >
              {{ tab.label }}
            </button>
          </nav>
        </header>

        <div class="trend-total">
          <strong>{{ trendTotal }}</strong>
          <span>{{ activeTrendLabel }} · 7 日累计</span>
        </div>

        <div class="chart-wrap">
          <svg viewBox="0 0 720 250" role="img" :aria-label="`${activeTrendLabel}近七天趋势图`">
            <defs>
              <linearGradient id="trend-fill" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0" stop-color="#0071e3" stop-opacity="0.2" />
                <stop offset="1" stop-color="#0071e3" stop-opacity="0" />
              </linearGradient>
            </defs>
            <line v-for="y in [34, 78, 122, 166, 210]" :key="y" x1="38" :y1="y" x2="692" :y2="y" class="chart-grid-line" />
            <path v-if="chartPoints.length" :d="chartAreaPath" fill="url(#trend-fill)" />
            <path v-if="chartPoints.length" :d="chartLinePath" class="chart-line" />
            <g v-for="point in chartPoints" :key="point.label">
              <circle :cx="point.x" :cy="point.y" r="4" class="chart-dot" />
              <text :x="point.x" y="238" text-anchor="middle" class="chart-label">{{ point.label }}</text>
            </g>
          </svg>
          <div v-if="!hasTrendData && !loading" class="chart-empty">近 7 天暂无{{ activeTrendLabel }}数据</div>
        </div>
      </article>

      <article class="dashboard-card distribution-card">
        <header class="card-heading">
          <div>
            <h2>生成类型分布</h2>
            <p>近 7 天任务构成</p>
          </div>
        </header>
        <div class="distribution-body">
          <div class="donut" :style="{ background: donutGradient }">
            <div>
              <strong>{{ distributionTotal.toLocaleString() }}</strong>
              <span>总任务</span>
            </div>
          </div>
          <div class="distribution-list">
            <div v-for="item in distributionItems" :key="item.key">
              <i :style="{ background: item.color }" />
              <span>{{ item.label }}</span>
              <strong>{{ item.percent }}%</strong>
              <small>{{ item.value.toLocaleString() }}</small>
            </div>
          </div>
        </div>
      </article>
    </section>

    <section class="dashboard-grid lower-grid">
      <article class="dashboard-card task-monitor-card">
        <header class="card-heading">
          <div>
            <h2>实时任务监控</h2>
            <p>最近提交的生成任务</p>
          </div>
          <button class="text-link" type="button" @click="router.push('/ai/calls')">
            查看全部 <ArrowRight />
          </button>
        </header>

        <div class="monitor-table-wrap">
          <table class="monitor-table">
            <thead>
              <tr>
                <th>任务 ID</th>
                <th>类型</th>
                <th>模型</th>
                <th>用户</th>
                <th>状态</th>
                <th>耗时</th>
                <th>积分</th>
              </tr>
            </thead>
            <tbody v-if="recentCalls.length">
              <tr v-for="call in recentCalls" :key="call.id">
                <td class="task-code">#{{ call.id }}</td>
                <td>{{ taskTypeLabel(call.task_type) }}</td>
                <td class="model-cell">{{ call.model_code || '未记录' }}</td>
                <td>{{ call.account }}</td>
                <td><span class="status-pill" :class="call.status">{{ statusLabel(call.status) }}</span></td>
                <td>{{ durationLabel(call.total_duration_seconds) }}</td>
                <td>{{ call.cost_point }}</td>
              </tr>
            </tbody>
          </table>
          <div v-if="!recentCalls.length" class="table-empty">{{ loading ? '正在同步任务…' : '暂无生成任务' }}</div>
        </div>
      </article>

      <div class="dashboard-side-stack">
        <article class="dashboard-card health-card">
          <header class="card-heading">
            <div>
              <h2>服务健康度</h2>
              <p>AI 服务商配置状态</p>
            </div>
          </header>
          <div v-if="operationalHealth" class="queue-latency-grid">
            <div>
              <span>图片/交互队列</span>
              <strong>{{ queueWaitLabel('interactive') }}</strong>
              <small>P95 · {{ queuePendingLabel('interactive') }}</small>
            </div>
            <div>
              <span>视频队列</span>
              <strong>{{ queueWaitLabel('video') }}</strong>
              <small>P95 · {{ queuePendingLabel('video') }}</small>
            </div>
          </div>
          <div class="provider-list">
            <button v-for="provider in providers.slice(0, 4)" :key="provider.code" type="button" @click="router.push('/ai/providers')">
              <span class="provider-mark">{{ provider.name.slice(0, 1).toUpperCase() }}</span>
              <span>
                <strong>{{ provider.name }}</strong>
                <small>{{ provider.code }}</small>
              </span>
              <em :class="{ offline: !provider.enabled }">{{ provider.enabled ? '正常' : '已停用' }}</em>
            </button>
            <div v-if="!providers.length" class="compact-empty">暂无服务商数据</div>
          </div>
          <button class="card-footer-link" type="button" @click="router.push('/ai/providers')">
            查看全部服务 <ArrowRight />
          </button>
        </article>

        <button class="alert-card" type="button" @click="openAlerts">
          <span class="alert-icon"><Bell /></span>
          <span>
            <strong>待处理告警 <b>{{ alertCount }}</b></strong>
            <small>{{ alertDescription }}</small>
          </span>
          <ArrowRight />
        </button>
      </div>
    </section>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, type Component } from 'vue'
import { useRouter } from 'vue-router'
import {
  ArrowRight,
  Bell,
  CircleCheck,
  Download,
  MagicStick,
  Money,
  Refresh,
  UserFilled,
  WarningFilled,
} from '@element-plus/icons-vue'
import {
  fetchAdminCalls,
  fetchAdminProviders,
  fetchDashboardSummary,
  fetchOperationalHealth,
  type AdminAiCall,
  type AdminAiProvider,
  type DashboardSummary,
  type OperationalHealth,
} from '../../api/admin'

type TrendKey = 'revenue' | 'tasks' | 'users'

const router = useRouter()
const loading = ref(true)
const error = ref('')
const summary = ref<DashboardSummary | null>(null)
const recentCalls = ref<AdminAiCall[]>([])
const providers = ref<AdminAiProvider[]>([])
const operationalHealth = ref<OperationalHealth | null>(null)
const operationalHealthUnavailable = ref(false)
const activeTrend = ref<TrendKey>('revenue')

const trendTabs: Array<{ key: TrendKey; label: string }> = [
  { key: 'revenue', label: '收入' },
  { key: 'tasks', label: '任务' },
  { key: 'users', label: '用户' },
]

const activeTrendLabel = computed(() => trendTabs.find((item) => item.key === activeTrend.value)?.label || '')

const metrics = computed<Array<{ label: string; value: string; caption: string; icon: Component; tone: string }>>(() => [
  {
    label: '今日收入',
    value: formatMoney(summary.value?.today_revenue || 0),
    caption: `累计收入 ${formatMoney(summary.value?.order_amount || 0)}`,
    icon: Money,
    tone: 'blue',
  },
  {
    label: '活跃用户',
    value: (summary.value?.active_users || 0).toLocaleString(),
    caption: `平台注册 ${Number(summary.value?.total_users || 0).toLocaleString()} 人`,
    icon: UserFilled,
    tone: 'slate',
  },
  {
    label: '今日生成任务',
    value: (summary.value?.today_tasks || 0).toLocaleString(),
    caption: `累计任务 ${Number(summary.value?.task_total || 0).toLocaleString()} 条`,
    icon: MagicStick,
    tone: 'violet',
  },
  {
    label: '任务成功率',
    value: `${Number(summary.value?.success_rate || 0).toFixed(1)}%`,
    caption: `成功完成 ${Number(summary.value?.success_tasks || 0).toLocaleString()} 条`,
    icon: CircleCheck,
    tone: 'green',
  },
])

const trendRows = computed(() => summary.value?.daily_trend || [])
const trendValues = computed(() => trendRows.value.map((row) => Number(row[activeTrend.value] || 0)))
const hasTrendData = computed(() => trendValues.value.some((value) => value > 0))
const chartMax = computed(() => Math.max(...trendValues.value, 1))
const chartPoints = computed(() => trendRows.value.map((row, index) => {
  const x = 38 + (654 / Math.max(trendRows.value.length - 1, 1)) * index
  const y = 210 - (Number(row[activeTrend.value] || 0) / chartMax.value) * 162
  return { x, y, label: row.label }
}))
const chartLinePath = computed(() => chartPoints.value.map((point, index) => `${index ? 'L' : 'M'} ${point.x} ${point.y}`).join(' '))
const chartAreaPath = computed(() => {
  if (!chartPoints.value.length) return ''
  const first = chartPoints.value[0]
  const last = chartPoints.value[chartPoints.value.length - 1]
  return `${chartLinePath.value} L ${last.x} 210 L ${first.x} 210 Z`
})
const trendTotal = computed(() => {
  const total = trendValues.value.reduce((sum, value) => sum + value, 0)
  return activeTrend.value === 'revenue' ? formatMoney(total) : total.toLocaleString()
})

const distributionConfig = [
  { key: 'image', label: '图像生成', color: '#0071e3' },
  { key: 'video', label: '视频生成', color: '#5e5ce6' },
  { key: 'audio', label: '音频生成', color: '#30a46c' },
  { key: 'text', label: '文本生成', color: '#d97706' },
] as const
const distributionTotal = computed(() => Object.values(summary.value?.type_distribution || {}).reduce((sum, value) => sum + Number(value), 0))
const distributionItems = computed(() => distributionConfig.map((item) => {
  const value = Number(summary.value?.type_distribution?.[item.key] || 0)
  return {
    ...item,
    value,
    percent: distributionTotal.value ? Math.round(value * 100 / distributionTotal.value) : 0,
  }
}))
const donutGradient = computed(() => {
  if (!distributionTotal.value) return 'conic-gradient(#e8e8ed 0 100%)'
  let cursor = 0
  const stops = distributionItems.value.map((item) => {
    const start = cursor
    cursor += item.value * 100 / distributionTotal.value
    return `${item.color} ${start}% ${cursor}%`
  })
  return `conic-gradient(${stops.join(', ')})`
})

const alertDescription = computed(() => {
  if (operationalHealthUnavailable.value) {
    return '运行健康状态暂时不可用，请检查管理后端、数据库和 Redis'
  }
  const health = operationalHealth.value
  if (health?.reasons.length) {
    const parts = []
    if (health.generation.stale_processing_count) parts.push(`${health.generation.stale_processing_count} 个停滞任务`)
    if (health.generation.oldest_pending_age_seconds) parts.push(`最长排队 ${health.generation.oldest_pending_age_seconds} 秒`)
    if (health.payments.successful_without_credit_count) parts.push(`${health.payments.successful_without_credit_count} 笔支付待补偿`)
    if (!parts.length) parts.push(`${health.reasons.length} 项服务运行异常`)
    return parts.join('、')
  }
  const alerts = summary.value?.alerts
  if (!alerts?.total) return '当前运行稳定，无需人工处理'
  const parts = []
  if (alerts.failed_tasks) parts.push(`${alerts.failed_tasks} 个失败任务`)
  if (alerts.stale_tasks) parts.push(`${alerts.stale_tasks} 个超时任务`)
  if (alerts.disabled_providers) parts.push(`${alerts.disabled_providers} 个停用服务`)
  return parts.join('、')
})
const alertCount = computed(() => (
  Number(summary.value?.alerts.total || 0)
  + Number(operationalHealth.value?.reasons.length || 0)
  + Number(operationalHealthUnavailable.value)
))

function formatMoney(value: number): string {
  return `¥${Number(value || 0).toLocaleString('zh-CN', { maximumFractionDigits: 2 })}`
}

function durationLabel(value?: number | null): string {
  return value === null || value === undefined ? '—' : `${value.toFixed(1)}s`
}

function queueWaitLabel(lane: 'interactive' | 'video'): string {
  const metric = operationalHealth.value?.generation.queue_wait_24h[lane]
  if (!metric?.sample_count || metric.p95_seconds === null) return '暂无样本'
  if (metric.p95_seconds < 60) return `${metric.p95_seconds} 秒`
  return `${(metric.p95_seconds / 60).toFixed(1)} 分钟`
}

function queuePendingLabel(lane: 'interactive' | 'video'): string {
  const pending = operationalHealth.value?.generation.pending_by_lane[lane]
  if (!pending?.count) return '当前无等待'
  const age = pending.oldest_age_seconds
  const oldest = age === null
    ? ''
    : age < 60
      ? `，最长 ${age} 秒`
      : `，最长 ${(age / 60).toFixed(1)} 分钟`
  return `${pending.count} 个等待${oldest}`
}

function statusLabel(status: string): string {
  if (status === 'success') return '已完成'
  if (status === 'failed') return '失败'
  if (status === 'running') return '处理中'
  return status || '未知'
}

function taskTypeLabel(type: string): string {
  if (type.includes('video')) return '视频'
  if (type.includes('audio') || type.includes('speech')) return '音频'
  if (type.includes('text') && !type.includes('image')) return '文本'
  return '图像'
}

function openAlerts() {
  if (operationalHealthUnavailable.value || operationalHealth.value?.reasons.length) {
    void router.push('/system/logs')
    return
  }
  void router.push({ path: '/ai/calls', query: { status: 'failed' } })
}

async function load() {
  loading.value = true
  error.value = ''
  operationalHealthUnavailable.value = false
  const [summaryResult, callsResult, providersResult, healthResult] = await Promise.allSettled([
    fetchDashboardSummary(),
    fetchAdminCalls({ page: 1, pageSize: 5, keyword: '' }),
    fetchAdminProviders({ page: 1, pageSize: 8, keyword: '' }),
    fetchOperationalHealth(),
  ])
  if (summaryResult.status === 'fulfilled') {
    summary.value = summaryResult.value
  } else {
    error.value = summaryResult.reason instanceof Error ? summaryResult.reason.message : '看板统计加载失败'
  }
  if (callsResult.status === 'fulfilled') recentCalls.value = callsResult.value.items
  if (providersResult.status === 'fulfilled') providers.value = providersResult.value.items
  if (healthResult.status === 'fulfilled') {
    operationalHealth.value = healthResult.value
  } else {
    operationalHealth.value = null
    operationalHealthUnavailable.value = true
  }
  loading.value = false
}

function exportReport() {
  if (!summary.value) return
  const rows = [
    ['指标', '数值'],
    ['今日收入', String(summary.value.today_revenue)],
    ['活跃用户', String(summary.value.active_users)],
    ['今日生成任务', String(summary.value.today_tasks)],
    ['任务成功率', `${summary.value.success_rate}%`],
    ['待处理告警', String(summary.value.alerts.total)],
  ]
  const csv = `\ufeff${rows.map((row) => row.map((cell) => `"${cell.replaceAll('"', '""')}"`).join(',')).join('\n')}`
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = `HiSpeed-运营报表-${new Date().toISOString().slice(0, 10)}.csv`
  link.click()
  URL.revokeObjectURL(url)
}

onMounted(() => void load())
</script>

<style scoped>
.dashboard-view { display: grid; gap: 22px; }
.dashboard-heading { display: flex; align-items: flex-end; justify-content: space-between; gap: 24px; }
.dashboard-kicker { margin: 0 0 8px; color: #86868b; font-size: 10px; font-weight: 750; letter-spacing: .14em; }
.dashboard-heading h1 { color: #1d1d1f; font-size: 32px; font-weight: 700; letter-spacing: -.035em; }
.dashboard-heading p:not(.dashboard-kicker) { margin: 8px 0 0; color: #6e6e73; font-size: 14px; }
.dashboard-actions { display: flex; gap: 10px; }
.dashboard-btn { height: 40px; display: inline-flex; align-items: center; gap: 7px; border: 1px solid #d2d2d7; border-radius: 10px; padding: 0 14px; color: #3a3a3c; background: rgba(255,255,255,.86); font-size: 13px; font-weight: 600; cursor: pointer; transition: .18s ease; }
.dashboard-btn:hover { border-color: #b8b8bd; background: #fff; transform: translateY(-1px); }
.dashboard-btn.is-primary { border-color: #0071e3; color: #fff; background: #0071e3; box-shadow: 0 7px 16px rgba(0,113,227,.18); }
.dashboard-btn svg { width: 16px; }
.dashboard-btn:disabled { opacity: .5; cursor: default; transform: none; }
.dashboard-notice { min-height: 44px; display: flex; align-items: center; gap: 10px; border: 1px solid #f0d29d; border-radius: 12px; padding: 0 14px; color: #7a4b0b; background: #fff9ed; font-size: 13px; }
.dashboard-notice svg { width: 17px; }
.dashboard-notice span { flex: 1; }
.dashboard-notice button { border: 0; color: #7a4b0b; background: transparent; font-weight: 650; cursor: pointer; }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 14px; }
.metric-card { min-width: 0; min-height: 132px; display: flex; align-items: flex-start; gap: 14px; border: 1px solid rgba(0,0,0,.07); border-radius: 18px; padding: 20px; background: rgba(255,255,255,.92); box-shadow: 0 1px 2px rgba(0,0,0,.02), 0 10px 28px rgba(0,0,0,.035); }
.metric-icon { width: 42px; height: 42px; flex: 0 0 auto; display: grid; place-items: center; border-radius: 13px; }
.metric-icon svg { width: 21px; }
.metric-icon.blue { color: #0071e3; background: #edf6ff; }
.metric-icon.slate { color: #4b5563; background: #f1f2f4; }
.metric-icon.violet { color: #5e5ce6; background: #f0efff; }
.metric-icon.green { color: #248a5b; background: #edf8f2; }
.metric-copy { min-width: 0; display: grid; gap: 3px; }
.metric-copy > span { color: #6e6e73; font-size: 12px; font-weight: 600; }
.metric-copy strong { overflow: hidden; color: #1d1d1f; font-size: clamp(25px,2vw,32px); line-height: 1.25; letter-spacing: -.04em; text-overflow: ellipsis; white-space: nowrap; }
.metric-copy small { color: #a1a1a6; font-size: 11px; white-space: nowrap; }
.dashboard-grid { display: grid; grid-template-columns: minmax(0,1.75fr) minmax(310px,.9fr); gap: 14px; align-items: stretch; }
.dashboard-card { min-width: 0; border: 1px solid rgba(0,0,0,.07); border-radius: 18px; background: rgba(255,255,255,.94); box-shadow: 0 1px 2px rgba(0,0,0,.02), 0 10px 30px rgba(0,0,0,.03); }
.card-heading { min-height: 70px; display: flex; align-items: center; justify-content: space-between; gap: 16px; padding: 18px 20px 12px; }
.card-heading h2 { color: #1d1d1f; font-size: 16px; font-weight: 680; letter-spacing: -.015em; }
.card-heading p { margin: 5px 0 0; color: #98989d; font-size: 11px; }
.segment-control { display: flex; gap: 2px; border-radius: 9px; padding: 3px; background: #f0f0f2; }
.segment-control button { height: 28px; border: 0; border-radius: 7px; padding: 0 12px; color: #77777c; background: transparent; font-size: 11px; font-weight: 600; cursor: pointer; }
.segment-control button.active { color: #1d1d1f; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,.1); }
.trend-total { display: flex; align-items: baseline; gap: 9px; padding: 0 20px; }
.trend-total strong { color: #1d1d1f; font-size: 25px; letter-spacing: -.035em; }
.trend-total span { color: #98989d; font-size: 11px; }
.chart-wrap { position: relative; height: 254px; padding: 0 10px 4px; }
.chart-wrap svg { width: 100%; height: 100%; overflow: visible; }
.chart-grid-line { stroke: #ededf0; stroke-width: 1; }
.chart-line { fill: none; stroke: #0071e3; stroke-linecap: round; stroke-linejoin: round; stroke-width: 3; }
.chart-dot { fill: #fff; stroke: #0071e3; stroke-width: 2.5; }
.chart-label { fill: #98989d; font-size: 10px; }
.chart-empty { position: absolute; inset: 70px 0 auto; color: #a1a1a6; text-align: center; font-size: 12px; }
.distribution-card { display: flex; flex-direction: column; }
.distribution-body { flex: 1; display: grid; grid-template-columns: minmax(128px,1fr) minmax(146px,1fr); align-items: center; gap: 20px; padding: 4px 24px 24px; }
.donut { position: relative; width: min(156px,100%); aspect-ratio: 1; display: grid; place-items: center; border-radius: 50%; }
.donut::before { width: 64%; aspect-ratio: 1; border-radius: 50%; background: #fff; box-shadow: inset 0 0 0 1px rgba(0,0,0,.03); content: ''; }
.donut > div { position: absolute; display: grid; justify-items: center; gap: 2px; }
.donut strong { color: #1d1d1f; font-size: 21px; letter-spacing: -.03em; }
.donut span { color: #98989d; font-size: 10px; }
.distribution-list { display: grid; gap: 13px; }
.distribution-list > div { display: grid; grid-template-columns: 7px 1fr auto; align-items: center; gap: 8px; }
.distribution-list i { width: 7px; height: 7px; border-radius: 50%; }
.distribution-list span { color: #515154; font-size: 12px; }
.distribution-list strong { color: #1d1d1f; font-size: 12px; }
.distribution-list small { grid-column: 2/4; display: none; color: #a1a1a6; }
.lower-grid { grid-template-columns: minmax(0,1.75fr) minmax(310px,.9fr); }
.task-monitor-card { overflow: hidden; }
.text-link { display: inline-flex; align-items: center; gap: 4px; border: 0; color: #0071e3; background: transparent; font-size: 12px; cursor: pointer; }
.text-link svg { width: 13px; }
.monitor-table-wrap { overflow-x: auto; padding: 0 14px 14px; }
.monitor-table { width: 100%; min-width: 700px; border-collapse: collapse; }
.monitor-table th { height: 36px; border-bottom: 1px solid #e8e8ed; color: #98989d; font-size: 10px; font-weight: 650; text-align: left; }
.monitor-table td { height: 47px; border-bottom: 1px solid #f0f0f2; color: #515154; font-size: 11px; }
.monitor-table tr:last-child td { border-bottom: 0; }
.monitor-table .task-code { color: #6e6e73; font-variant-numeric: tabular-nums; }
.monitor-table .model-cell { max-width: 140px; overflow: hidden; color: #1d1d1f; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.status-pill { display: inline-flex; align-items: center; border-radius: 999px; padding: 4px 8px; font-size: 10px; font-weight: 650; }
.status-pill.success { color: #217a4c; background: #edf8f2; }
.status-pill.running { color: #0066cc; background: #edf6ff; }
.status-pill.failed { color: #b42318; background: #fff0ef; }
.table-empty { padding: 38px 0; color: #a1a1a6; text-align: center; font-size: 12px; }
.dashboard-side-stack { min-width: 0; display: grid; grid-template-rows: 1fr auto; gap: 14px; }
.health-card { overflow: hidden; }
.queue-latency-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 8px; padding: 0 14px 10px; }
.queue-latency-grid > div { min-width: 0; display: grid; gap: 2px; border: 1px solid #e8e8ed; border-radius: 10px; padding: 9px 10px; background: #fafafa; }
.queue-latency-grid span { color: #6e6e73; font-size: 9px; }
.queue-latency-grid strong { color: #1d1d1f; font-size: 13px; }
.queue-latency-grid small { overflow: hidden; color: #98989d; font-size: 9px; text-overflow: ellipsis; white-space: nowrap; }
.provider-list { padding: 0 14px; }
.provider-list > button { width: 100%; min-height: 52px; display: grid; grid-template-columns: 34px 1fr auto; align-items: center; gap: 10px; border: 0; border-bottom: 1px solid #f0f0f2; padding: 6px 4px; color: inherit; background: transparent; text-align: left; cursor: pointer; }
.provider-mark { width: 30px; height: 30px; display: grid; place-items: center; border: 1px solid #e5e5e7; border-radius: 9px; color: #515154; background: #fafafa; font-size: 11px; font-weight: 750; }
.provider-list button > span:nth-child(2) { min-width: 0; display: grid; gap: 2px; }
.provider-list strong { overflow: hidden; color: #1d1d1f; font-size: 11px; text-overflow: ellipsis; white-space: nowrap; }
.provider-list small { color: #a1a1a6; font-size: 9px; }
.provider-list em { display: flex; align-items: center; gap: 5px; color: #248a5b; font-size: 10px; font-style: normal; }
.provider-list em::before { width: 6px; height: 6px; border-radius: 50%; background: currentColor; content: ''; }
.provider-list em.offline { color: #98989d; }
.compact-empty { padding: 32px 0; color: #a1a1a6; text-align: center; font-size: 11px; }
.card-footer-link { width: 100%; height: 42px; display: flex; align-items: center; justify-content: space-between; border: 0; border-top: 1px solid #f0f0f2; padding: 0 18px; color: #0071e3; background: #fff; font-size: 11px; cursor: pointer; }
.card-footer-link svg { width: 13px; }
.alert-card { min-height: 84px; display: grid; grid-template-columns: 38px 1fr 16px; align-items: center; gap: 12px; border: 1px solid #f0d7aa; border-radius: 16px; padding: 15px; color: inherit; background: #fffaf1; text-align: left; cursor: pointer; }
.alert-icon { width: 38px; height: 38px; display: grid; place-items: center; border-radius: 11px; color: #b66a00; background: #fff0d5; }
.alert-icon svg { width: 18px; }
.alert-card > span:nth-child(2) { min-width: 0; display: grid; gap: 4px; }
.alert-card strong { color: #3a3021; font-size: 13px; }
.alert-card strong b { margin-left: 4px; color: #b66a00; }
.alert-card small { overflow: hidden; color: #8c7656; font-size: 10px; text-overflow: ellipsis; white-space: nowrap; }
.alert-card > svg { width: 14px; color: #a18c6d; }
@media (max-width: 1280px) {
  .metric-grid { grid-template-columns: repeat(2,minmax(0,1fr)); }
  .dashboard-grid, .lower-grid { grid-template-columns: 1fr; }
  .distribution-body { grid-template-columns: 170px 1fr; }
}

/* Dark operations console theme shared with the rest of Admin. */
.dashboard-heading h1,
.metric-copy strong,
.card-heading h2,
.trend-total strong,
.donut strong,
.distribution-list strong,
.monitor-table .model-cell,
.provider-list strong { color: #f5f5f7; }
.dashboard-heading p:not(.dashboard-kicker),
.metric-copy > span,
.card-heading p,
.trend-total span,
.donut span,
.chart-label,
.table-empty,
.compact-empty { color: #8e8e93; }
.dashboard-kicker { color: #0a84ff; }
.dashboard-btn { border-color: #343438; color: #d1d1d6; background: #171719; box-shadow: none; }
.dashboard-btn:hover { border-color: #4a4a4f; background: #202023; }
.dashboard-btn.is-primary { border-color: #0a84ff; background: #0a84ff; box-shadow: 0 8px 22px rgba(10,132,255,.2); }
.dashboard-notice { border-color: rgba(255,159,10,.3); color: #ffd18a; background: rgba(255,159,10,.08); }
.dashboard-notice button { color: #ffb340; }
.metric-card,
.dashboard-card { border-color: #2a2a2d; background: linear-gradient(145deg, #151516, #111112); box-shadow: inset 0 1px 0 rgba(255,255,255,.025), 0 16px 42px rgba(0,0,0,.18); }
.metric-icon.blue { color: #0a84ff; background: rgba(10,132,255,.1); }
.metric-icon.slate { color: #d1d1d6; background: rgba(255,255,255,.06); }
.metric-icon.violet { color: #bf9dff; background: rgba(191,157,255,.1); }
.metric-icon.green { color: #4fd083; background: rgba(48,209,88,.1); }
.metric-copy small { color: #636366; }
.segment-control { background: #09090a; box-shadow: inset 0 0 0 1px #2c2c2e; }
.segment-control button { color: #8e8e93; }
.segment-control button.active { color: #49a1ff; background: rgba(10,132,255,.13); box-shadow: inset 0 0 0 1px rgba(10,132,255,.28); }
.chart-grid-line { stroke: #29292c; }
.chart-line { stroke: #0a84ff; }
.chart-dot { fill: #111112; stroke: #0a84ff; }
.chart-empty { color: #636366; }
.donut::before { background: #131314; box-shadow: inset 0 0 0 1px #2a2a2d; }
.distribution-list span { color: #b8b8bd; }
.monitor-table th { border-color: #2a2a2d; color: #77777c; }
.monitor-table td { border-color: #242426; color: #b8b8bd; }
.monitor-table .task-code { color: #8e8e93; }
.status-pill.success { color: #55d88a; background: rgba(48,209,88,.1); }
.status-pill.running { color: #64b5ff; background: rgba(10,132,255,.12); }
.status-pill.failed { color: #ff7770; background: rgba(255,69,58,.1); }
.provider-list > button { border-color: #252527; }
.queue-latency-grid > div { border-color: #2a2a2d; background: #19191b; }
.queue-latency-grid span,
.queue-latency-grid small { color: #77777c; }
.queue-latency-grid strong { color: #f5f5f7; }
.provider-list > button:hover { background: rgba(255,255,255,.025); }
.provider-mark { border-color: #303034; color: #d1d1d6; background: #1c1c1e; }
.provider-list em { color: #55d88a; }
.card-footer-link { border-color: #29292c; color: #0a84ff; background: #121213; }
.alert-card { border-color: rgba(255,159,10,.28); background: linear-gradient(145deg, rgba(255,159,10,.1), rgba(255,159,10,.045)); }
.alert-icon { color: #ffb340; background: rgba(255,159,10,.13); }
.alert-card strong { color: #f5f5f7; }
.alert-card strong b { color: #ffb340; }
.alert-card small { color: #9b8565; }
.alert-card > svg { color: #8e8e93; }

@media (max-width: 760px) {
  .dashboard-heading { align-items: flex-start; flex-direction: column; gap: 14px; }
  .dashboard-heading h1 { font-size: 28px; overflow-wrap: anywhere; }
  .dashboard-actions { flex-wrap: wrap; }
  .metric-grid { grid-template-columns: 1fr; }
  .card-heading { flex-wrap: wrap; padding-inline: 14px; }
  .segment-control { max-width: 100%; flex-wrap: wrap; }
  .distribution-body { grid-template-columns: 1fr; justify-items: center; padding: 4px 14px 18px; }
  .distribution-list { width: 100%; }
  .trend-total { flex-wrap: wrap; }
  .metric-copy small { white-space: normal; }
}
</style>
