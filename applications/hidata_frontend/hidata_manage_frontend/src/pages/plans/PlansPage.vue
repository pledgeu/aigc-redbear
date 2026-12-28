<template>
  <section>
    <header class="page-header"><div><p class="eyebrow">商业</p><h1>套餐管理</h1><p class="page-description">配置订阅价格、积分额度与任务并发能力</p></div><button class="primary-btn" type="button" @click="onCreate"><CirclePlus /><span>新增套餐</span></button></header>
    <AdminMetricStrip :items="pageMetrics" />
    <div class="admin-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead><tr><th>编码</th><th>名称</th><th>价格</th><th>首月积分 / 周期总积分</th><th>并发 / 日上限</th><th>状态</th><th>操作</th></tr></thead>
        <tbody><tr v-for="plan in rows" :key="plan.code">
          <td class="cell">{{ plan.code }}</td><td class="cell">{{ plan.name }}</td><td>{{ currencySymbol(plan.currency) }}{{ Number(plan.price || 0).toLocaleString() }}</td><td>{{ Number(plan.points || 0).toLocaleString() }}<small v-if="plan.features?.total_points != null"> / {{ Number(plan.features.total_points).toLocaleString() }}</small></td><td>{{ plan.max_concurrent_tasks ?? '—' }} / {{ plan.max_tasks_per_day ?? '不限' }}</td>
          <td><span class="badge" :class="plan.enabled ? 'badge--enabled' : 'badge--neutral'">{{ plan.enabled ? '上架' : '下架' }}</span></td>
          <td class="admin-row-actions"><button class="ghost-btn" type="button" @click="onEdit(plan)">编辑</button><button class="ghost-btn" type="button" @click="onToggle(plan)">{{ plan.enabled ? '下架' : '上架' }}</button><button class="ghost-btn danger" type="button" @click="onDelete(plan)">删除</button></td>
        </tr></tbody>
      </table>
      <AdminState v-else :loading="loading" :not-found="notFound" :error="error" />
    </div>
    <Transition name="toast"><div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'"><span>{{ toast.text }}</span></div></Transition>

    <div v-if="formOpen" class="admin-modal-mask" @click.self="closeForm">
      <form class="admin-modal admin-modal--wide" @submit.prevent="submit">
        <div class="admin-modal-head"><div><p class="eyebrow">订阅产品</p><h3>{{ editingCode ? '编辑套餐' : '新增套餐' }}</h3><p>价格、积分与配额会直接影响用户购买和任务执行。</p></div><button class="modal-close" type="button" aria-label="关闭" @click="closeForm">×</button></div>
        <div class="admin-form-grid">
          <div class="admin-field"><label>套餐编码 *</label><input v-model.trim="form.code" required :disabled="!!editingCode" placeholder="如 pro-monthly" /><small>创建后不可修改。</small></div>
          <div class="admin-field"><label>套餐名称 *</label><input v-model.trim="form.name" required placeholder="如 专业版" /></div>
          <div class="admin-field admin-field--full"><label>套餐介绍（展示在用户购买页）</label><textarea v-model.trim="form.description" rows="3" maxlength="500" placeholder="介绍适用人群、创作场景与套餐价值；积分和周期将由系统展示。"></textarea></div>
          <div class="admin-field"><label>价格 *</label><div class="admin-input-prefix"><select v-model="form.currency"><option value="CNY">CNY ¥</option><option value="USD">USD $</option><option value="HKD">HKD HK$</option></select><input v-model.number="form.price" type="number" min="0" step="0.01" /></div></div>
          <div class="admin-field"><label>{{ form.tier ? '整个付费周期总积分' : '每期赠送积分' }}</label><input v-model.number="form.points" type="number" min="0" step="1" /></div>
          <div class="admin-field"><label>会员等级</label><select v-model="form.tier"><option value="">普通套餐</option><option value="basic">基础会员</option><option value="advanced">高级会员</option></select></div>
          <div class="admin-field"><label>付费周期</label><select v-model="form.period"><option value="monthly">月付</option><option value="quarterly">季付（权益分 3 期发放）</option><option value="yearly">年付（权益分 12 期发放）</option></select></div>
          <div class="admin-field"><label>并发任务上限 *</label><input v-model.number="form.max_concurrent_tasks" type="number" min="1" step="1" /><small>至少允许 1 个并发任务。</small></div>
          <div class="admin-field"><label>每日任务上限</label><input v-model.number="form.max_tasks_per_day" type="number" min="1" step="1" placeholder="留空表示不限" /><small>留空时不设置每日上限。</small></div>
        </div>
        <div class="plan-preview-card"><div><small>用户每期支付</small><strong>{{ currencySymbol(form.currency) }}{{ Number(form.price || 0).toLocaleString() }}</strong></div><div><small>{{ form.tier ? '周期总积分（按月发放）' : '获得积分' }}</small><strong>{{ Number(form.points || 0).toLocaleString() }}</strong></div><div><small>任务额度</small><strong>{{ form.max_concurrent_tasks }} 并发 · {{ form.max_tasks_per_day || '不限量' }}</strong></div></div>
        <p v-if="formError" class="admin-form-error">{{ formError }}</p>
        <div class="admin-modal-actions"><button class="ghost-btn" type="button" :disabled="submitting" @click="closeForm">取消</button><button class="primary-btn" type="submit" :disabled="!canSubmit || submitting">{{ submitting ? '保存中…' : editingCode ? '保存修改' : '创建套餐' }}</button></div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { CirclePlus } from '@element-plus/icons-vue'
import AdminState from '../../components/AdminState.vue'
import AdminMetricStrip from '../../components/AdminMetricStrip.vue'
import { useAdminList, useAdminToast } from '../../composables/useAdminList'
import { createPlan, deletePlan, fetchAdminPlans, togglePlan, updatePlan, type AdminPlan } from '../../api/admin'

const { rows, total, loading, notFound, error } = useAdminList((params) => fetchAdminPlans(params))
const { toast, show } = useAdminToast()
const pageMetrics = computed(() => [
  { label: '套餐总数', value: total.value.toLocaleString(), hint: '订阅产品配置', tone: 'blue' as const },
  { label: '本页已上架', value: rows.value.filter((plan) => plan.enabled).length, hint: '用户可购买', tone: 'green' as const },
  { label: '最高套餐价', value: `¥${Math.max(0, ...rows.value.map((plan) => Number(plan.price || 0))).toLocaleString()}`, hint: '本页套餐价格', tone: 'amber' as const },
  { label: '积分额度', value: rows.value.reduce((sum, plan) => sum + Number(plan.points || 0), 0).toLocaleString(), hint: '本页套餐积分合计', tone: 'blue' as const },
])
const formOpen = ref(false)
const editingCode = ref('')
const submitting = ref(false)
const formError = ref('')
const planFeatures = ref<Record<string, unknown>>({})
const form = reactive({ tier: '', period: 'monthly', seats: 1, code: '', name: '', description: '', points: 0, price: 0, currency: 'CNY', max_concurrent_tasks: 10, max_tasks_per_day: null as number | null | '' })
const codePattern = /^[A-Za-z0-9][A-Za-z0-9._-]*$/
const isNonNegativeInteger = (value: unknown) => Number.isInteger(Number(value)) && Number(value) >= 0
const canSubmit = computed(() => !!form.code && codePattern.test(form.code) && !!form.name && Number(form.price) >= 0 && isNonNegativeInteger(form.points) && Number.isInteger(Number(form.max_concurrent_tasks)) && Number(form.max_concurrent_tasks) >= 1 && (form.max_tasks_per_day === null || form.max_tasks_per_day === '' || (Number.isInteger(Number(form.max_tasks_per_day)) && Number(form.max_tasks_per_day) >= 1)))
function onCreate() { planFeatures.value = {}; form.tier = ''; form.period = 'monthly'; form.seats = 1; editingCode.value = ''; Object.assign(form, { code: '', name: '', description: '', points: 0, price: 0, currency: 'CNY', max_concurrent_tasks: 10, max_tasks_per_day: null }); formError.value = ''; formOpen.value = true }
function onEdit(plan: AdminPlan) { planFeatures.value = plan.features || {}; form.tier = String(planFeatures.value.membership_tier || ''); form.period = String(planFeatures.value.billing_period || 'monthly'); form.seats = Number(planFeatures.value.seats || 1); editingCode.value = plan.code; Object.assign(form, { code: plan.code, name: plan.name, description: plan.description || '', points: Number(planFeatures.value.total_points ?? (Number(plan.points || 0) * (Number(planFeatures.value.duration_months) || 1))), price: Number(plan.price || 0), currency: plan.currency || 'CNY', max_concurrent_tasks: plan.max_concurrent_tasks ?? 10, max_tasks_per_day: plan.max_tasks_per_day ?? null }); formError.value = ''; formOpen.value = true }
function closeForm() { if (!submitting.value) formOpen.value = false }
async function submit() {
  formError.value = ''
  if (!canSubmit.value) { formError.value = !codePattern.test(form.code) ? '套餐编码格式不正确。' : '请检查价格、积分和任务配额，数值不能为负。'; return }
  submitting.value = true
  try {
    const months = form.period === 'yearly' ? 12 : form.period === 'quarterly' ? 3 : 1
    const features = { ...planFeatures.value, ...(form.tier ? { membership_tier: form.tier, billing_period: form.period, duration_months: months, duration_days: months * 30, period_days: 30, points_validity: 'monthly', total_points: Number(form.points), seats: Number(form.seats) } : {}) }
    if (!form.tier) { for (const key of ['membership_tier', 'billing_period', 'duration_months', 'period_days', 'duration_days', 'points_validity', 'total_points', 'seats']) delete (features as Record<string, unknown>)[key] }
    const input = { features, code: form.code, name: form.name, description: form.description || undefined, points: form.tier ? Math.ceil(Number(form.points) / months) : Number(form.points), price: Number(form.price), currency: form.currency, max_concurrent_tasks: Number(form.max_concurrent_tasks), max_tasks_per_day: form.max_tasks_per_day ? Number(form.max_tasks_per_day) : null }
    if (editingCode.value) await updatePlan(editingCode.value, input); else await createPlan(input)
    formOpen.value = false; show('info', editingCode.value ? '套餐修改已保存' : '套餐创建成功')
    const refreshed = await fetchAdminPlans({ page: 1, pageSize: 20, keyword: '' }); rows.value = refreshed.items; total.value = refreshed.total
  } catch (err) { formError.value = err instanceof Error ? err.message : '保存失败' } finally { submitting.value = false }
}
async function onToggle(plan: AdminPlan) { try { const updated = await togglePlan(plan.code); plan.enabled = updated.enabled; show('info', plan.enabled ? '已上架' : '已下架') } catch (err) { show('warn', err instanceof Error ? err.message : '操作失败') } }
async function onDelete(plan: AdminPlan) { if (!window.confirm(`确定删除套餐「${plan.code}」吗？`)) return; try { await deletePlan(plan.code); rows.value = rows.value.filter((item) => item.code !== plan.code); total.value = Math.max(0, total.value - 1); show('info', '删除成功') } catch (err) { show('warn', err instanceof Error ? err.message : '删除失败') } }
function currencySymbol(currency?: string) { if (currency === 'USD') return '$'; if (currency === 'HKD') return 'HK$'; return '¥' }
</script>
