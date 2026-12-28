<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">商业</p>
        <h1>积分管理</h1>
        <p class="page-description">审计积分流水并处理人工增减调整</p>
      </div>
      <button class="primary-btn" type="button" @click="onAdjust">
        <EditPen />
        <span>手动调整积分</span>
      </button>
    </header>

    <AdminMetricStrip :items="pageMetrics" />

    <div class="admin-toolbar">
      <label class="search-box">
        <Search />
        <input
          v-model.trim="keyword"
          type="search"
          placeholder="搜索账号"
          @keyup.enter="search"
        />
      </label>
    </div>

    <AdminMetricStrip class="consumption-summary" :items="consumptionMetrics" aria-live="polite" />

    <div class="admin-panel">
      <table v-if="rows.length && !notFound && !error" class="admin-table" :aria-busy="loading">
        <thead>
          <tr>
            <th>类型 / 流水号</th>
            <th>账号</th>
            <th>变动</th>
            <th>变动后可用余额</th>
            <th>原因</th>
            <th>操作管理员</th>
            <th>时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="txn in rows" :key="txn.id">
            <td class="transaction-identity">
              <strong>{{ transactionLabel(txn.transaction_type) }}</strong>
              <small>{{ txn.transaction_no || `#${txn.id}` }}</small>
            </td>
            <td class="cell">{{ txn.account }}</td>
            <td>
              <span :style="{ color: txn.change >= 0 ? '#159455' : '#d92d20' }">
                {{ txn.change >= 0 ? '+' : '' }}{{ txn.change }}
              </span>
            </td>
            <td>{{ txn.balance }}</td>
            <td class="cell">
              {{ txn.reason || '—' }}
              <small v-if="txn.related_id && ['order', 'generate_task'].includes(txn.related_type || '')" class="transaction-reference">
                {{ txn.related_type === 'order' ? '订单' : '任务' }} #{{ txn.related_id }}
              </small>
            </td>
            <td class="cell">
              <template v-if="txn.operator">
                {{ txn.operator.account }}
                <small class="transaction-reference">{{ txn.operator.username }} / ID {{ txn.operator.id }}</small>
              </template>
              <template v-else>{{ txn.transaction_type?.startsWith('admin_') ? '历史记录未记录' : '系统' }}</template>
            </td>
            <td class="cell">{{ txn.created_at }}</td>
          </tr>
        </tbody>
      </table>
      <AdminState v-else :loading="loading" :not-found="notFound" :error="error" />
    </div>

    <div v-if="totalPages > 1 && !error" class="pagination-bar">
      <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button>
      <span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 条</span>
      <button :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button>
    </div>

    <Transition name="toast">
      <div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'">
        <span>{{ toast.text }}</span>
      </div>
    </Transition>

    <div v-if="formOpen" class="admin-modal-mask" @click.self="!submitting && (formOpen = false)">
      <form class="admin-modal" @submit.prevent="submit">
        <h3>手动调整积分</h3>
        <label>账号 *</label>
        <input v-model.trim="form.account" required placeholder="用户账号" :disabled="submitting" />
        <label>调整值 *（正数加、负数减）</label>
        <input v-model.number="form.change_amount" type="number" required placeholder="如 +500 或 -200" :disabled="submitting" />
        <label>原因</label>
        <input v-model.trim="form.reason" maxlength="200" placeholder="如：管理员充值 / 手动扣减" :disabled="submitting" />
        <p v-if="adjustError" role="alert">{{ adjustError }}</p>
        <div class="admin-modal-actions">
          <button class="ghost-btn" type="button" :disabled="submitting" @click="formOpen = false">取消</button>
          <button class="primary-btn" type="submit" :disabled="submitting">确认调整</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { EditPen, Search } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminList, useAdminToast } from '../composables/useAdminList'
import { createPointAdjustment, fetchAdminPoints } from '../api/admin'

const {
  rows,
  summary,
  total,
  totalPages,
  page,
  keyword,
  loading,
  notFound,
  error,
  search,
  changePage,
} = useAdminList((params) => fetchAdminPoints(params))

const { toast, show } = useAdminToast()

function transactionLabel(type = '') {
  if (type.startsWith('membership_')) return '会员权益'
  if (type.startsWith('task_recovery_charge')) return '恢复任务冻结'
  if (type.startsWith('task_recovery_refund')) return '恢复任务退回'
  return ({ order_grant: '订单入账', task_cost: '任务冻结', task_adjustment: '结算差额',
    task_refund: '任务退回', admin_adjust: '人工调整', points_expired: '积分到期',
    admin_refund: '订单退款回收' } as Record<string, string>)[type] || '积分变动'
}

const consumptionMetrics = computed(() => {
  const unavailable = notFound.value || error.value || !summary.value
  const scope = summary.value?.keyword
    ? `账号包含「${summary.value.keyword}」的全部匹配用户`
    : '全部账号'
  return [{
    label: '累计消耗积分',
    value: loading.value ? '加载中…' : unavailable ? '—' : summary.value!.total_consumed.toLocaleString(),
    hint: loading.value ? '正在统计全部历史消耗' : unavailable
      ? '累计消耗暂不可用，请重新搜索刷新'
      : `${scope} · 全部历史成功任务实际结算积分，不含退款、冻结及人工扣减`,
    tone: 'red' as const,
  }]
})

const pageMetrics = computed(() => {
  const unavailable = loading.value || error.value || notFound.value
  const display = (value: string) => unavailable ? (loading.value ? '加载中…' : '—') : value
  const issued = rows.value.filter((txn) => txn.change > 0).reduce((sum, txn) => sum + Number(txn.change), 0)
  const consumed = rows.value.filter((txn) => txn.change < 0).reduce((sum, txn) => sum + Math.abs(Number(txn.change)), 0)
  return [
    { label: '流水总数', value: display(total.value.toLocaleString()), hint: '当前筛选结果', tone: 'blue' as const },
    { label: '本页发放', value: display(`+${issued.toLocaleString()}`), hint: '积分增加合计', tone: 'green' as const },
    { label: '本页扣减', value: display(`-${consumed.toLocaleString()}`), hint: '积分减少合计', tone: 'red' as const },
    { label: '本页净变动', value: display((issued - consumed).toLocaleString()), hint: '发放减去扣减', tone: 'amber' as const },
  ]
})

const formOpen = ref(false)
const submitting = ref(false)
const adjustPoints = createPointAdjustment()
const adjustError = ref('')
const form = reactive({
  account: '',
  change_amount: 0,
  reason: '管理员调整',
})

function onAdjust() {
  adjustError.value = ''
  form.account = ''
  form.change_amount = 0
  form.reason = '管理员调整'
  formOpen.value = true
}

async function submit() {
  if (submitting.value) return
  if (!form.account || !Number.isSafeInteger(form.change_amount) || form.change_amount === 0) {
    adjustError.value = '请填写账号及有效的非零整数积分'
    return
  }
  adjustError.value = ''
  submitting.value = true
  try {
    const txn = await adjustPoints({
      account: form.account,
      change_amount: form.change_amount,
      reason: form.reason.trim() || '管理员调整',
    })
    formOpen.value = false
    show('info', txn.replayed ? '该笔调整已入账，未重复操作' : '调整成功')
    void search()
  } catch (err) {
    adjustError.value = err instanceof Error ? err.message : '调整失败，请先核对积分流水'
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.transaction-identity small,
.transaction-reference {
  display: block;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.consumption-summary {
  grid-template-columns: minmax(0, 1fr);
}
</style>
