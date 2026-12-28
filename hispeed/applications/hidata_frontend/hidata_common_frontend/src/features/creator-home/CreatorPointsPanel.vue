<template>
  <div class="creator-points-panel">
    <section class="creator-points-overview" aria-label="积分账户概览" :aria-busy="overviewLoading">
      <div class="creator-points-main">
        <span>当前可用积分</span>
        <strong :title="`${format(overview?.balance)} 积分`">{{ compact(overview?.balance) }}</strong>
        <small>准确余额 {{ format(overview?.balance) }} 积分</small>
      </div>
      <div class="creator-points-secondary"><span>冻结积分</span><strong>{{ format(overview?.frozen_balance) }}</strong><small>任务预留，结算后多退少补</small></div>
      <div class="creator-points-secondary"><span>累计实际消耗</span><strong>{{ format(overview?.total_consumed) }}</strong><small>已完成任务的实际扣费</small></div>
      <button class="creator-points-buy" @click="emit('navigate', '/payment?tab=recharge&mode=point_recharge')">购买积分 <span aria-hidden="true">↗</span></button>
      <p v-if="overviewError" class="creator-points-error" role="alert">概览加载失败：{{ overviewError }} <button @click="loadOverview">重试</button></p>
    </section>
    <section v-if="batches" class="creator-point-batches" aria-label="积分批次">
      <article v-for="item in batchCards" :key="item.kind"><span>{{ item.label }}</span><strong>{{ format(item.value) }}</strong><small>可用积分</small></article>
    </section>

    <div class="creator-points-links">
      <p>任务消耗以结算金额为准；预扣与退回可在积分流水中查看。</p>
      <button @click="emit('navigate', `/payment?tab=${tab}`)">查看完整记录 →</button>
    </div>

    <div class="creator-points-tabs" role="tablist" aria-label="积分记录类型">
      <button role="tab" :aria-selected="tab === 'consumption'" :class="{ 'is-active': tab === 'consumption' }" @click="changeTab('consumption')">消耗明细</button>
      <button role="tab" :aria-selected="tab === 'transactions'" :class="{ 'is-active': tab === 'transactions' }" @click="changeTab('transactions')">积分流水</button>
    </div>

    <form v-if="tab === 'consumption'" class="creator-points-search" @submit.prevent="search"><input v-model="searchInput" aria-label="搜索消耗记录" placeholder="搜索任务名称、订单号或模型" maxlength="100"><button type="submit">搜索</button></form>
    <div class="creator-points-table-wrap" :aria-busy="loading">
      <table class="creator-points-table">
        <thead v-if="tab === 'consumption'"><tr><th>时间</th><th>模型</th><th>任务</th><th>实际消耗</th><th>状态</th></tr></thead>
        <thead v-else><tr><th>时间</th><th>类型</th><th>说明</th><th>积分变动</th><th>变动后余额</th></tr></thead>
        <tbody v-if="!loading && !error && items.length && tab === 'consumption'">
          <tr v-for="item in tasks" :key="item.task_id"><td data-label="时间">{{ dateLabel(item.created_at) }}</td><td data-label="模型">{{ modelDisplayLabel(item.model_name) }}</td><td data-label="任务"><strong>{{ taskTitle(item.title) }}</strong><small>{{ item.task_id }}</small></td><td data-label="实际消耗"><strong>{{ costLabel(item) }}</strong><small v-if="item.status !== 'success' && !['failed', 'cancelled'].includes(item.status)">预计 {{ format(item.quoted_point) }} 积分</small></td><td data-label="状态"><span class="creator-points-status" :class="{ 'is-success': item.status === 'success' }">{{ taskStatus(item.status) }}</span></td></tr>
        </tbody>
        <tbody v-else-if="!loading && !error && items.length">
          <tr v-for="item in transactions" :key="item.transaction_no"><td data-label="时间">{{ dateLabel(item.created_at) }}</td><td data-label="类型"><strong>{{ transactionLabel(item.transaction_type) }}</strong></td><td data-label="说明"><span>{{ modelDisplayText(item.description || '积分账户变动') }}</span><small>{{ item.metadata?.task_id || item.metadata?.task_no || item.metadata?.payment_no || item.transaction_no }}</small></td><td data-label="积分变动"><strong :class="item.change_amount > 0 ? 'creator-points-positive' : ''">{{ item.change_amount > 0 ? '+' : '' }}{{ format(item.change_amount) }}</strong></td><td data-label="变动后余额" class="creator-points-balance" :title="`${format(item.balance_after)} 积分`">{{ format(item.balance_after) }}</td></tr>
        </tbody>
      </table>
      <p v-if="loading" class="creator-points-empty" role="status">正在加载记录…</p>
      <p v-else-if="error" class="creator-points-empty" role="alert">{{ error }} <button @click="loadItems">重试</button></p>
      <p v-else-if="!items.length" class="creator-points-empty">{{ keyword ? '没有找到匹配记录，试试其他关键词。' : tab === 'consumption' ? '暂无消耗记录。完成创作后，实际扣费会显示在这里。' : '暂无积分流水。账户余额变化会显示在这里。' }}</p>
    </div>
    <footer class="creator-points-pagination"><span>共 {{ total }} 条 · 第 {{ page }} / {{ pageCount }} 页</span><div><button :disabled="loading || page <= 1" @click="page--">上一页</button><button :disabled="loading || page >= pageCount" @click="page++">下一页</button></div></footer>
  </div>
</template>

<script setup lang="ts">
import { modelDisplayLabel, modelDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, onMounted, ref, watch } from 'vue'
import { dateLabel, paymentRequest } from '../../pages/payment/payment-api'

type Tab = 'consumption' | 'transactions'
type Overview = { balance: number; frozen_balance: number; total_consumed: number }
type Task = { task_id: string; title: string; model_name: string; status: string; cost_point: number; quoted_point: number; created_at: string }
type Transaction = { transaction_no: string; transaction_type: string; change_amount: number; balance_after: number; description: string; metadata?: { task_id?: string; task_no?: string; payment_no?: string }; created_at: string }
const props = defineProps<{ initialTab: Tab }>()
const emit = defineEmits<{ navigate: [path: string] }>()
const tab = ref<Tab>(props.initialTab)
const overview = ref<Overview | null>(null)
const batches = ref<{ totals: Record<string, number> } | null>(null)
const batchCards = computed(() => batches.value ? [{ kind: 'membership', label: '会员积分', value: batches.value.totals.membership || 0 }, { kind: 'gift', label: '赠送积分', value: batches.value.totals.gift || 0 }, { kind: 'group', label: '班组积分', value: batches.value.totals.group || 0 }] : [])
const overviewLoading = ref(false)
const overviewError = ref('')
const items = ref<(Task | Transaction)[]>([])
const tasks = computed(() => items.value as Task[])
const transactions = computed(() => items.value as Transaction[])
const loading = ref(false)
const error = ref('')
const page = ref(1)
const total = ref(0)
const pageSize = 10
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const searchInput = ref('')
const keyword = ref('')
const format = (value?: number) => value == null ? '—' : Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 2 })
const compact = (value?: number) => value == null ? '—' : Number(value).toLocaleString('zh-CN', { notation: 'compact', maximumFractionDigits: 2 })
const taskTitle = (value: string) => ({ video_generation: '视频生成', image_generation: '图片生成', text_generation: '文本生成', 'tool-upscale-transfer': '画质增强', 'tool-erase-transfer': '智能擦除' })[value?.trim().toLowerCase().replace(/\s+/g, '_')] || value || '创作任务'
const costLabel = (item: Task) => ['failed', 'cancelled'].includes(item.status) || (item.status === 'success' && item.cost_point <= 0) ? '0' : item.status === 'success' ? `−${format(item.cost_point)}` : '待结算'
let overviewRequest = 0
let itemsRequest = 0

async function loadOverview() {
  const request = ++overviewRequest
  overviewLoading.value = true
  overviewError.value = ''
  try { const [result, lotResult] = await Promise.all([paymentRequest<Overview>('/api/billing/points/overview'), paymentRequest<{ totals: Record<string, number> }>('/api/billing/points/batches')]); if (request === overviewRequest) { overview.value = result; batches.value = lotResult } }
  catch (cause) { if (request === overviewRequest) overviewError.value = cause instanceof Error ? cause.message : '请稍后重试' }
  finally { if (request === overviewRequest) overviewLoading.value = false }
}
async function loadItems() {
  const request = ++itemsRequest
  loading.value = true
  error.value = ''
  try {
    const path = tab.value === 'consumption' ? 'points/consumption' : 'point-transactions'
    const query = new URLSearchParams({ offset: String((page.value - 1) * pageSize), limit: String(pageSize), keyword: tab.value === 'consumption' ? keyword.value : '' })
    const result = await paymentRequest<{ items: (Task | Transaction)[]; total: number }>(`/api/billing/${path}?${query}`)
    if (request === itemsRequest) { items.value = result.items; total.value = result.total }
  } catch (cause) { if (request === itemsRequest) { items.value = []; total.value = 0; error.value = cause instanceof Error ? cause.message : '记录加载失败' } }
  finally { if (request === itemsRequest) loading.value = false }
}
function changeTab(next: Tab) { if (tab.value === next) return; tab.value = next; items.value = []; total.value = 0; if (page.value === 1) void loadItems(); else page.value = 1 }
function search() { keyword.value = searchInput.value.trim(); if (page.value === 1) void loadItems(); else page.value = 1 }
watch(page, () => { void loadItems() })
const taskStatus = (value: string) => ({ success: '已结算', failed: '失败 · 不计消耗', cancelled: '已取消', pending: '等待处理', queued: '排队中', running: '生成中', processing: '处理中' })[value] || value
function transactionLabel(value: string) { if (value.startsWith('task_recovery_charge')) return '恢复任务扣费'; if (value.startsWith('task_recovery_refund')) return '恢复任务返还'; return ({ referral_reward: '赠送积分', referral_reversal: '邀请返利收回', order_grant: '充值 / 套餐到账', task_cost: '任务积分预扣', task_refund: '任务积分退回', task_adjustment: '任务差额结算', admin_adjustment: '账户积分调整', register_grant: '注册赠送' })[value] || '积分调整' }
onMounted(() => { void loadOverview(); void loadItems() })
</script>
