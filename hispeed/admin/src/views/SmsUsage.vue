<template>
  <section class="sms-usage-view">
    <header class="page-header">
      <div>
        <p class="eyebrow">财务中心</p>
        <h1>短信发送与套餐</h1>
        <p class="page-description">读取腾讯云官方发送统计和套餐包余量，每 60 秒自动同步；云端统计可能存在延迟。</p>
      </div>
      <button class="primary-btn" type="button" :disabled="loading" @click="load(true)">
        {{ loading ? '同步中…' : '同步腾讯云数据' }}
      </button>
    </header>

    <template v-if="overview">
      <div v-if="error" class="sms-advisory is-warning" role="status">
        <strong>同步失败，当前保留上次成功读取的数据</strong>
        <span>{{ error }}</span>
      </div>
      <div class="sms-source-row">
        <span>{{ overview.provider }}</span>
        <span>应用 {{ overview.sdk_app_id }}</span>
        <span>更新于 {{ formatDateTime(overview.updated_at) }}</span>
      </div>

      <AdminMetricStrip :items="metrics" />

      <div v-if="overview.package_summary.active_package_count === 0" class="sms-advisory is-warning">
        <strong>腾讯云当前返回的可用套餐余量为 0 条</strong>
        <span>未识别到生效中的套餐包，请核对购买套餐的腾讯云账号及短信应用。统计接口不会返回套餐购买金额。</span>
      </div>
      <div v-else-if="overview.package_summary.remaining <= 1000" class="sms-advisory is-warning">
        <strong>短信套餐余量偏低</strong>
        <span>当前仅剩 {{ number(overview.package_summary.remaining) }} 条，建议及时续购，避免验证码发送中断。</span>
      </div>

      <section class="sms-section">
        <header>
          <div><h2>发送统计</h2><p>提交量是提交的短信条数；提交成功表示腾讯云受理成功，计费条数包含长短信拆分后的扣费条数。</p></div>
        </header>
        <div class="admin-panel">
          <table class="admin-table sms-stat-table">
            <thead><tr><th>统计区间</th><th>提交短信</th><th>提交成功</th><th>计费条数</th><th>提交成功率</th></tr></thead>
            <tbody>
              <tr v-for="row in statisticsRows" :key="row.label">
                <td class="cell"><strong>{{ row.label }}</strong><small>{{ row.range }}</small></td>
                <td>{{ number(row.value.request_count) }}</td>
                <td>{{ number(row.value.success_count) }}</td>
                <td><strong>{{ number(row.value.fee_count) }}</strong></td>
                <td>{{ successRate(row.value) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>

      <section class="sms-section">
        <header>
          <div><h2>套餐包明细</h2><p>余量按当前生效套餐汇总，赠送包和购买包分开统计。</p></div>
        </header>
        <div v-if="overview.packages.length" class="admin-panel">
          <table class="admin-table">
            <thead><tr><th>套餐包编号</th><th>类型</th><th>总条数</th><th>已使用</th><th>剩余</th><th>有效期</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="item in overview.packages" :key="item.id">
                <td><code>{{ item.id }}</code></td>
                <td>{{ item.type === 'purchased' ? '购买套餐' : '赠送套餐' }}</td>
                <td>{{ number(item.amount) }}</td>
                <td>{{ number(item.used) }}</td>
                <td><strong>{{ number(item.remaining) }}</strong></td>
                <td>{{ shortDate(item.effective_at) }} 至 {{ shortDate(item.expires_at) }}</td>
                <td><span class="sms-status" :class="`is-${item.status}`">{{ statusLabel(item.status) }}</span></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="sms-empty">腾讯云未返回套餐包记录</div>
      </section>

      <p class="sms-footnote">数据来自腾讯云 SmsPackagesStatistics 与 SendStatusStatistics 接口。套餐已使用量和发送计费条数可能因统计窗口不同而不同。</p>
    </template>

    <AdminState v-else :loading="loading" :error="error" :not-found="false" />
  </section>
</template>

<script setup lang="ts">
import { computed, onActivated, onBeforeUnmount, onDeactivated, onMounted, ref } from 'vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import AdminState from '../components/AdminState.vue'
import { formatSmsDate } from '../utils/smsDate'
import {
  fetchSmsOverview,
  type SmsOverview,
  type SmsPackageItem,
  type SmsSendStatistics,
} from '../api/admin'

const overview = ref<SmsOverview | null>(null)
const loading = ref(false)
const error = ref('')
let refreshTimer: number | null = null

const number = (value: number) => Number(value || 0).toLocaleString('zh-CN')
const formatDateTime = (value: string) => formatSmsDate(value, true)
const shortDate = (value: string) => formatSmsDate(value)

const metrics = computed(() => {
  const summary = overview.value?.package_summary
  const stats = overview.value?.send_statistics
  if (!summary || !stats) return []
  return [
    { label: '当前套餐剩余', value: number(summary.remaining), hint: `可用套餐共 ${summary.active_package_count} 个`, tone: summary.remaining <= 1000 ? 'amber' as const : 'green' as const },
    { label: '套餐累计已用', value: number(summary.historical_used), hint: `当前有效套餐已用 ${number(summary.active_used)} 条`, tone: 'blue' as const },
    { label: '近 30 天提交成功', value: number(stats.last_30_days.success_count), hint: `共提交 ${number(stats.last_30_days.request_count)} 条`, tone: 'green' as const },
    { label: '近 30 天计费条数', value: number(stats.last_30_days.fee_count), hint: '腾讯云实际计费口径', tone: 'amber' as const },
  ]
})

const statisticsRows = computed<Array<{ label: string; range: string; value: SmsSendStatistics }>>(() => {
  const stats = overview.value?.send_statistics
  if (!stats) return []
  return [
    { label: '今日', range: rangeLabel(stats.today), value: stats.today },
    { label: '近 7 天', range: rangeLabel(stats.last_7_days), value: stats.last_7_days },
    { label: '近 30 天', range: rangeLabel(stats.last_30_days), value: stats.last_30_days },
  ]
})

function rangeLabel(value: SmsSendStatistics): string {
  return `${shortDate(value.begin_time)} — ${shortDate(value.end_time)}`
}

function successRate(value: SmsSendStatistics): string {
  if (!value.request_count) return '—'
  return `${((value.success_count / value.request_count) * 100).toFixed(1)}%`
}

function statusLabel(status: SmsPackageItem['status']): string {
  return { active: '使用中', upcoming: '待生效', expired: '已过期', exhausted: '已用完' }[status]
}

async function load(refresh = false) {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    overview.value = await fetchSmsOverview(refresh)
  } catch (err) {
    error.value = err instanceof Error ? err.message : '短信统计加载失败'
  } finally {
    loading.value = false
  }
}

function startAutoRefresh() {
  stopAutoRefresh()
  refreshTimer = window.setInterval(() => void load(), 60_000)
}

function stopAutoRefresh() {
  if (refreshTimer !== null) {
    window.clearInterval(refreshTimer)
    refreshTimer = null
  }
}

onMounted(() => {
  void load()
  startAutoRefresh()
})
onActivated(() => {
  if (overview.value) void load()
  startAutoRefresh()
})
onDeactivated(stopAutoRefresh)
onBeforeUnmount(stopAutoRefresh)
</script>

<style scoped>
.sms-source-row { display: flex; flex-wrap: wrap; gap: 8px; margin: -8px 0 18px; }
.sms-source-row span { padding: 6px 10px; border: 1px solid #2a2a2d; border-radius: 999px; color: #8e8e93; background: #151516; font-size: 11px; }
.sms-advisory { display: flex; flex-direction: column; gap: 5px; margin: 18px 0; padding: 14px 16px; border: 1px solid rgba(255,159,10,.28); border-radius: 12px; color: #ffd08a; background: rgba(255,159,10,.07); }
.sms-advisory span { color: #a8a8ad; font-size: 12px; line-height: 1.6; }
.sms-section { margin-top: 26px; }
.sms-section > header { display: flex; justify-content: space-between; align-items: flex-end; margin-bottom: 12px; }
.sms-section h2 { color: #f5f5f7; font-size: 17px; }
.sms-section header p, .sms-footnote { margin: 5px 0 0; color: #737378; font-size: 11px; line-height: 1.7; }
.sms-stat-table td:first-child strong, .sms-stat-table td:first-child small { display: block; }
.sms-stat-table td:first-child small { margin-top: 4px; color: #737378; }
.sms-status { display: inline-flex; padding: 4px 8px; border-radius: 999px; color: #8e8e93; background: #2a2a2d; font-size: 10px; }
.sms-status.is-active { color: #77dd8c; background: rgba(48,209,88,.12); }
.sms-status.is-upcoming { color: #64b5ff; background: rgba(10,132,255,.12); }
.sms-empty { display: grid; min-height: 120px; place-items: center; border: 1px dashed #303034; border-radius: 14px; color: #737378; font-size: 12px; }
.sms-footnote { margin-top: 14px; }
@media (max-width: 1280px) { .sms-usage-view .admin-panel { overflow-x: auto; } .sms-usage-view table { min-width: 880px; } }
</style>
