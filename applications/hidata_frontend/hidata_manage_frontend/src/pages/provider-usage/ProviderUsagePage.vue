<template>
  <section>
    <header class="page-header">
      <div><p class="eyebrow">财务中心</p><h1>服务商消耗与成本</h1><p class="page-description">按服务商分别统计用户消耗的积分和平台支付的成本。</p></div>
      <button class="primary-btn" type="button" :disabled="loading" @click="loadUsage">{{ loading ? '查询中…' : '刷新数据' }}</button>
    </header>
    <form class="admin-toolbar provider-usage-filter" @submit.prevent="loadUsage">
      <label>开始日期 <input v-model="startDate" type="date" /></label>
      <label>结束日期 <input v-model="endDate" type="date" /></label>
      <button class="primary-btn" type="submit" :disabled="loading">查询</button>
      <button class="ghost-btn" type="button" :disabled="loading" @click="setRange(7)">近 7 天</button>
      <button class="ghost-btn" type="button" :disabled="loading" @click="setRange(30)">近 30 天</button>
      <button class="ghost-btn" type="button" :disabled="loading" @click="setRange(0)">全部时间</button>
    </form>
    <template v-if="report">
      <AdminMetricStrip :items="metrics" />
      <p class="provider-usage-note">统计区间：{{ report.start_date || '最早记录' }} 至 {{ report.end_date || '现在' }}，按任务创建时间（北京时间）筛选。按任务结算记录或报价快照核算。表内人民币成本不含税。</p>
      <div class="admin-panel">
        <table class="admin-table">
          <thead><tr><th>服务商</th><th>积分消耗</th><th>已记录成本（人民币）</th><th>结算成本</th><th>估算成本</th><th>成功 / 失败 / 处理中</th><th>缺少成本记录</th></tr></thead>
          <tbody><tr v-for="item in report.items" :key="item.provider_code || 'unassigned'">
            <td class="cell"><strong>{{ crbDisplayText(item.provider_name) }}</strong><small class="provider-usage-code">{{ crbDisplayText(item.provider_code) || '未归属' }}</small></td>
            <td>{{ item.consumed_points.toLocaleString() }}</td>
            <td>{{ money(item.total_cost_cny) }}<small v-if="item.provider_code === 'azure_openai' && item.metered_cost_usd != null" class="provider-usage-code">用量核算 ${{ item.metered_cost_usd }}</small></td><td>{{ money(item.settled_cost_cny) }}</td><td>{{ money(item.estimated_cost_cny) }}</td>
            <td>{{ item.success_count }} / {{ item.failed_count }} / {{ item.pending_count }}</td>
            <td><span :class="{ 'provider-usage-missing': item.missing_cost_tasks > 0 }">{{ item.missing_cost_tasks }} 条</span></td>
          </tr></tbody>
          <tfoot><tr><td>合计</td><td>{{ report.totals.consumed_points.toLocaleString() }}</td><td>{{ money(report.totals.total_cost_cny) }}</td><td>{{ money(report.totals.settled_cost_cny) }}</td><td>{{ money(report.totals.estimated_cost_cny) }}</td><td>{{ report.totals.success_count }} / {{ report.totals.failed_count }} / {{ report.totals.pending_count }}</td><td>{{ report.totals.missing_cost_tasks }} 条</td></tr></tfoot>
        </table>
      </div>
      <p class="provider-usage-note">积分不包含冻结额度或已退回积分。供应商已完成但平台交付失败的任务仍计入已记录成本；缺少成本数据的任务不按零成本估算。</p>
      <section v-if="azureRow && report.azure_accounting" class="admin-panel azure-accounting">
        <h2>Azure 用量与账单核对</h2>
        <p class="provider-usage-note">按已配置的 Azure 单价计算美元费用。已收到月账单的月份采用账单汇率；其他月份暂按 {{ report.azure_accounting.provisional_usd_cny_rate || '未配置' }} 折算，计入估算成本。未配置单价或缺少完整用量的成功任务显示为缺少成本记录。</p>
        <p v-if="azureRow?.uncertain_failed_tasks" class="provider-usage-note">另有 {{ azureRow.uncertain_failed_tasks }} 条失败任务没有完整用量回执，不推算费用。整月核对差额为零表示账单金额已由列出的用量解释。</p>
        <table v-if="report.azure_accounting.invoices.length" class="admin-table">
          <thead><tr><th>账单月份</th><th>用量核算（USD）</th><th>供应商账单（USD）</th><th>差额（USD）</th><th>汇率 / 税率</th><th>含税账单（CNY）</th></tr></thead>
          <tbody><tr v-for="invoice in report.azure_accounting.invoices" :key="invoice.month"><td>{{ invoice.month }}</td><td>${{ invoice.metered_cost_usd }}</td><td>${{ invoice.invoice_cost_usd }}</td><td :class="{ 'provider-usage-missing': Number(invoice.difference_usd) !== 0 }">${{ invoice.difference_usd }}</td><td>{{ invoice.usd_cny_rate }} / {{ Number(invoice.tax_rate) * 100 }}%</td><td>{{ money(invoice.total_cny) }}</td></tr></tbody>
        </table>
        <p v-else class="provider-usage-note">选择完整账单月份可查看含税金额及对账差额。</p>
        <template v-if="report.azure_accounting.external_requests.length">
          <h3>已计入成本的本地测试 / 外部调用</h3>
          <p class="provider-usage-note">以下调用使用同一 Azure 资源，已计入上方成本，不增加线上任务数或用户积分。</p>
          <table class="admin-table"><thead><tr><th>日期</th><th>用途</th><th>Azure 请求 ID</th><th>费用（USD）</th></tr></thead><tbody><tr v-for="entry in report.azure_accounting.external_requests" :key="entry.request_id"><td>{{ entry.occurred_on }}</td><td>{{ entry.description }}</td><td>{{ entry.request_id }}</td><td>${{ entry.cost_usd }}</td></tr></tbody></table>
        </template>
        <details><summary>Azure 成本单价（USD / 百万 tokens）</summary><table class="admin-table"><thead><tr><th>部署</th><th>生效日期</th><th>文本输入</th><th>图片输入</th><th>图片输出</th></tr></thead><tbody><tr v-for="tariff in report.azure_accounting.tariffs" :key="tariff.version"><td>{{ tariff.deployment }}</td><td>{{ tariff.effective_from }}</td><td>{{ tariff.usd_per_million.text_input }}</td><td>{{ tariff.usd_per_million.image_input }}</td><td>{{ tariff.usd_per_million.image_output }}</td></tr></tbody></table></details>
      </section>
    </template>
    <AdminState v-else :loading="loading" :error="crbDisplayText(error)" :not-found="notFound" />
  </section>
</template>

<script setup lang="ts">
import { crbDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, onActivated, onMounted, ref } from 'vue'
import AdminState from '../../components/AdminState.vue'
import AdminMetricStrip from '../../components/AdminMetricStrip.vue'
import { fetchProviderUsage, type ProviderUsageReport } from '../../api/admin'

const shanghaiDate = (daysAgo = 0) => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit'
}).format(new Date(Date.now() - daysAgo * 86400000))
const startDate = ref(shanghaiDate(29))
const endDate = ref(shanghaiDate())
const report = ref<ProviderUsageReport | null>(null)
const azureRow = computed(() => report.value?.items.find(item => item.provider_code === 'azure_openai'))
const loading = ref(false)
const error = ref('')
const notFound = ref(false)
const money = (value: string) => new Intl.NumberFormat('zh-CN', { style: 'currency', currency: 'CNY' }).format(Number(value))
const metrics = computed(() => {
  const totals = report.value?.totals
  if (!totals) return []
  return [
    { label: '积分消耗', value: totals.consumed_points.toLocaleString(), hint: '成功任务实际扣除积分', tone: 'blue' as const },
    { label: '已记录成本', value: money(totals.total_cost_cny), hint: '含已登记外部调用，不含税', tone: 'amber' as const },
    { label: '成功任务', value: totals.success_count.toLocaleString(), hint: `共 ${totals.task_count.toLocaleString()} 条任务`, tone: 'green' as const },
    { label: '缺少成本记录', value: totals.missing_cost_tasks.toLocaleString(), hint: '未计入成本合计的任务', tone: 'red' as const }
  ]
})
async function loadUsage() {
  if (loading.value) return
  if (startDate.value && endDate.value && startDate.value > endDate.value) { error.value = '开始日期不能晚于结束日期'; report.value = null; return }
  loading.value = true; error.value = ''; notFound.value = false; report.value = null
  try { report.value = await fetchProviderUsage(startDate.value, endDate.value) }
  catch (err) { notFound.value = (err as { isNotFound?: boolean }).isNotFound === true; error.value = err instanceof Error ? err.message : '消耗与成本查询失败' }
  finally { loading.value = false }
}
function setRange(days: number) { startDate.value = days ? shanghaiDate(days - 1) : ''; endDate.value = days ? shanghaiDate() : ''; void loadUsage() }
onMounted(() => void loadUsage())
onActivated(() => void loadUsage())
</script>

<style scoped>
.provider-usage-filter { flex-wrap: wrap; gap: 12px; }
.provider-usage-filter label { display: flex; align-items: center; gap: 8px; color: var(--text-muted, #9ba5b7); }
.provider-usage-filter input { padding: 9px 12px; border: 1px solid #303747; border-radius: 8px; background: #131822; color: #eef2fa; color-scheme: dark; }
.provider-usage-note { margin: 16px 0; color: var(--text-muted, #9ba5b7); font-size: 13px; line-height: 1.7; }
.provider-usage-code { display: block; margin-top: 4px; color: #9ba5b7; }
.provider-usage-missing { color: #f6bd60; }
tfoot { font-weight: 600; }
.azure-accounting { margin-top: 24px; overflow-x: auto; }
.azure-accounting h2, .azure-accounting h3 { margin: 20px 0 12px; }
.azure-accounting details { margin: 20px 0; }
</style>
