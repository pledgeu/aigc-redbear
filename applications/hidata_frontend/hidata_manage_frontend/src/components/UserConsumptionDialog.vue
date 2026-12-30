<template>
  <div class="admin-modal-mask consumption-mask" @click.self="emit('close')">
    <article ref="dialog" class="admin-modal consumption-dialog" role="dialog" aria-modal="true" aria-labelledby="consumption-title" tabindex="-1" @keydown="onKeydown">
      <div class="admin-modal-head">
        <div>
          <p class="eyebrow">用户管理 / 积分消耗</p>
          <h3 id="consumption-title">模型调用与积分消耗</h3>
          <p>查看全平台或指定用户在所选时间范围内的积分消耗。</p>
        </div>
        <button class="modal-close" type="button" aria-label="关闭模型调用与积分消耗" @click="emit('close')">×</button>
      </div>

      <div class="consumption-presets" role="group" aria-label="统计口径">
        <button type="button" :class="{ active: mode === 'usage' }" @click="setMode('usage')">全部调用记录（按提交时间）</button>
        <button type="button" :class="{ active: mode === 'consumption' }" @click="setMode('consumption')">成功消耗（按完成时间）</button>
      </div>
      <section class="consumption-filter" aria-label="消耗统计时间范围">
        <div class="consumption-filter-head"><strong>统计对象</strong><span>{{ scopeLabel }}</span></div>
        <div class="consumption-presets" role="group" aria-label="统计对象">
          <button type="button" :class="{ active: scope === 'all' }" :aria-pressed="scope === 'all'" @click="setScope('all')">全部用户</button>
          <button type="button" :class="{ active: scope === 'user' }" :aria-pressed="scope === 'user'" @click="setScope('user')">指定用户</button>
        </div>
        <div v-if="scope === 'user'" class="consumption-user-picker">
          <form class="consumption-user-search" @submit.prevent="searchUsers(1)">
            <input v-model.trim="userKeyword" type="search" aria-label="搜索统计用户" placeholder="搜索账号、昵称、手机号或邮箱" />
            <button class="ghost-btn" type="submit" :disabled="usersLoading">{{ usersLoading ? '搜索中…' : '搜索用户' }}</button>
          </form>
          <label class="admin-field"><span>选择用户</span>
            <select v-model.number="selectedUserId" :disabled="usersLoading" @change="chooseUser">
              <option :value="0" disabled>请选择要查看的用户</option>
              <option v-for="candidate in userOptions" :key="candidate.id" :value="candidate.id">{{ candidate.username || candidate.account }} · {{ candidate.account }} · #{{ candidate.id }}</option>
            </select>
          </label>
          <p v-if="usersError" class="admin-form-error" role="alert">{{ usersError }}</p>
          <p v-else-if="!usersLoading && !candidates.length" class="consumption-filter-note">未找到匹配用户，请换一个关键词搜索。</p>
          <div v-if="usersTotal > pageSize" class="consumption-user-pages">
            <span>匹配 {{ usersTotal }} 位用户</span>
            <button class="ghost-btn" type="button" :disabled="usersPage <= 1 || usersLoading" @click="searchUsers(usersPage - 1)">上一批</button>
            <button class="ghost-btn" type="button" :disabled="usersPage * pageSize >= usersTotal || usersLoading" @click="searchUsers(usersPage + 1)">下一批</button>
          </div>
        </div>
        <div class="consumption-filter-head"><strong>选择时间范围</strong><span>北京时间 · 含开始和结束当天</span></div>
        <div class="consumption-presets" role="group" aria-label="快捷日期范围">
          <button v-for="preset in presets" :key="preset.key" type="button" :class="{ active: activePreset === preset.key }" :aria-pressed="activePreset === preset.key" @click="selectPreset(preset.key)">{{ preset.label }}</button>
        </div>
        <form class="consumption-date-form" @submit.prevent="query">
          <label class="admin-field"><span>开始日期</span><input v-model="startDate" type="date" required min="0001-01-01" max="9999-12-30" @input="activePreset = ''" /></label>
          <span class="consumption-date-separator">至</span>
          <label class="admin-field"><span>结束日期</span><input v-model="endDate" type="date" required min="0001-01-01" max="9999-12-30" @input="activePreset = ''" /></label>
          <button class="primary-btn" type="submit">{{ loading ? '重新查询' : '查询' }}</button>
        </form>
        <p v-if="validationError" class="admin-form-error" role="alert">{{ validationError }}</p>
        <p v-else-if="datesChanged" class="consumption-filter-note">日期已修改，点击“查询”更新统计与明细。</p>
      </section>

      <div class="consumption-results" :aria-busy="loading" aria-live="polite">
        <p class="consumption-range">{{ scopeLabel }} · {{ appliedStart }} 至 {{ appliedEnd }}</p>
        <div class="consumption-metrics">
          <div><span>区间消耗积分</span><strong>{{ result ? result.summary.total_consumed_points.toLocaleString() : '—' }}<small>积分</small></strong><p>所选区间内成功任务的实际结算</p></div>
          <div><span>{{ mode === 'usage' ? '调用次数' : '成功任务数' }}</span><strong>{{ result ? result.total.toLocaleString() : '—' }}<small>个</small></strong><p>{{ mode === 'usage' ? '每个任务计一次，含失败及进行中；不含供应商重试' : '包含结算积分为 0 的成功任务' }}</p></div>
        </div>
        <div class="consumption-detail-head">
          <div><h4>消耗明细</h4><span>{{ mode === 'usage' ? '按提交时间倒序' : '按完成时间倒序' }} · 导出含模型汇总、参数及全部明细</span></div>
          <button class="ghost-btn consumption-export" type="button" :disabled="!canExport" :title="datesChanged ? '请先查询修改后的日期范围' : '导出当前统计范围内的汇总与全部明细'" @click="exportExcel"><Download />{{ exporting ? '导出中…' : '导出 Excel' }}</button>
        </div>
        <p v-if="exportError" class="admin-form-error" role="alert">{{ exportError }}</p>
        <div v-if="scope === 'user' && !selectedUser" class="consumption-state">请搜索并选择用户，查看该用户的消耗总额与明细。</div>
        <div v-else-if="loading" class="consumption-state" role="status">正在读取积分消耗…</div>
        <div v-else-if="error" class="consumption-state">
          <p class="admin-form-error" role="alert">{{ error }}</p>
          <button class="ghost-btn" type="button" @click="loadPage(page)">重新加载</button>
        </div>
        <template v-else-if="result">
          <div v-if="result.items.length" class="consumption-table-wrap">
            <table class="admin-table consumption-table">
              <thead><tr><th>提交 / 完成时间</th><th>用户</th><th>任务</th><th>类型 / 模型 / 参数</th><th>状态</th><th>消耗积分</th></tr></thead>
              <tbody>
                <tr v-for="item in result.items" :key="item.id">
                  <td class="consumption-time">{{ item.submitted_at || '—' }}<small>{{ item.finished_at || '尚未完成' }}</small></td>
                  <td><strong>{{ item.username || item.account }}</strong><small>{{ item.account }} · #{{ item.user_id }}</small></td>
                  <td><strong>{{ item.title || taskTypeLabel(item.task_type) }}</strong><small class="consumption-task-no">{{ item.task_no }}</small></td>
                  <td><strong>{{ taskTypeLabel(item.task_type) }}</strong><small>{{ crbDisplayText(item.model) || '未记录模型' }}</small><details><summary>查看参数</summary><pre>{{ JSON.stringify(item.params || {}, null, 2) }}</pre><p v-if="item.prompt">{{ item.prompt }}</p></details></td>
                  <td>{{ statusLabel(item.status) }}</td>
                  <td class="consumption-amount">{{ item.cost_point.toLocaleString() }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div v-else class="consumption-state"><strong>该时间范围内暂无消耗记录</strong><p>可以扩大日期范围后重新查询。</p></div>
          <div v-if="result.total" class="pagination-bar consumption-pagination">
            <span>共 {{ result.total.toLocaleString() }} 条 · 每页 {{ pageSize }} 条</span>
            <div><button type="button" :disabled="page <= 1" @click="loadPage(page - 1)">上一页</button><span>{{ page }} / {{ totalPages }}</span><button type="button" :disabled="page >= totalPages" @click="loadPage(page + 1)">下一页</button></div>
          </div>
        </template>
      </div>
      <p class="consumption-footnote">{{ mode === 'usage' ? '按提交时间统计调用，跨日完成的任务仍归入提交日。' : '按完成时间统计成功任务。' }}此表仅计成功任务的实际结算。中断后按回执核账的扣费请在积分流水中核对。</p>
    </article>
  </div>
</template>

<script setup lang="ts">
import { crbDisplayText } from '@hidata/frontend-sdk/model-display'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Download } from '@element-plus/icons-vue'
import { exportAdminUserConsumption, fetchAdminUserConsumption, fetchAdminUsers, type AdminUser, type AdminUserConsumption } from '../api/admin'

const props = defineProps<{ user?: AdminUser }>()
const emit = defineEmits<{ close: [] }>()
const mode = ref<'consumption' | 'usage'>('usage')
function setMode(next: 'consumption' | 'usage') { mode.value = next; void query() }
function statusLabel(status?: string) { return ({ success: '成功', failed: '失败', processing: '进行中', pending: '排队中', cancelled: '已取消' } as Record<string, string>)[status || 'success'] || status }
const scope = ref<'all' | 'user'>(props.user ? 'user' : 'all')
const selectedUser = ref<AdminUser | null>(props.user || null)
const selectedUserId = ref(props.user?.id || 0)
const scopeLabel = computed(() => scope.value === 'all' ? '全部用户' : selectedUser.value ? `${selectedUser.value.username || selectedUser.value.account} · ${selectedUser.value.account} · #${selectedUser.value.id}` : '未选择用户')
const userKeyword = ref('')
const candidates = ref<AdminUser[]>([])
const usersLoading = ref(false)
const usersError = ref('')
const usersPage = ref(1)
const usersTotal = ref(0)
const userOptions = computed(() => selectedUser.value && !candidates.value.some((user) => user.id === selectedUser.value?.id) ? [selectedUser.value, ...candidates.value] : candidates.value)
let userController: AbortController | null = null
let appliedUserKeyword = ''
const presets = [
  { key: 'today', label: '今天' },
  { key: 'week', label: '近 7 天' },
  { key: 'month', label: '近 30 天' },
  { key: 'this-month', label: '本月' },
] as const
type Preset = typeof presets[number]['key']
const activePreset = ref<Preset | ''>('month')
const startDate = ref('')
const endDate = ref('')
const appliedStart = ref('')
const appliedEnd = ref('')
const datesChanged = computed(() => startDate.value !== appliedStart.value || endDate.value !== appliedEnd.value)
const result = ref<AdminUserConsumption | null>(null)
const page = ref(1)
const pageSize = 20
const totalPages = computed(() => Math.max(1, Math.ceil((result.value?.total || 0) / pageSize)))
const loading = ref(false)
const error = ref('')
const exporting = ref(false)
const exportError = ref('')
const canExport = computed(() => !!result.value && !loading.value && !exporting.value && !datesChanged.value)
const validationError = ref('')
const dialog = ref<HTMLElement | null>(null)
let controller: AbortController | null = null
let exportController: AbortController | null = null
let previousFocus: HTMLElement | null = null

function setScope(next: 'all' | 'user') {
  scope.value = next
  if (next === 'user' && !candidates.value.length) void searchUsers(1)
  if (next === 'user' && !selectedUser.value) {
    cancelExport()
    controller?.abort()
    loading.value = false
    result.value = null
    error.value = ''
    validationError.value = ''
    return
  }
  void query()
}

async function searchUsers(nextPage: number) {
  userController?.abort()
  const request = new AbortController()
  userController = request
  if (nextPage === 1) appliedUserKeyword = userKeyword.value
  usersLoading.value = true
  usersError.value = ''
  try {
    const data = await fetchAdminUsers({ page: nextPage, pageSize, keyword: appliedUserKeyword, signal: request.signal })
    if (request.signal.aborted) return
    candidates.value = data.items
    usersTotal.value = data.total
    usersPage.value = nextPage
  } catch (err) {
    if (!request.signal.aborted) usersError.value = err instanceof Error ? err.message : '用户搜索失败，请重试'
  } finally {
    if (!request.signal.aborted) usersLoading.value = false
  }
}

function chooseUser() {
  selectedUser.value = userOptions.value.find((user) => user.id === selectedUserId.value) || null
  void query()
}

function shanghaiToday() {
  const parts = new Intl.DateTimeFormat('en', { timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(new Date())
  const part = (type: string) => parts.find((item) => item.type === type)!.value
  return `${part('year')}-${part('month')}-${part('day')}`
}

function selectPreset(preset: Preset) {
  activePreset.value = preset
  const today = shanghaiToday()
  endDate.value = today
  const start = new Date(`${today}T00:00:00Z`)
  start.setUTCDate(start.getUTCDate() - (preset === 'week' ? 6 : preset === 'month' ? 29 : 0))
  startDate.value = preset === 'this-month' ? `${today.slice(0, 7)}-01` : start.toISOString().slice(0, 10)
  void query()
}

async function query() {
  cancelExport()
  controller?.abort()
  loading.value = false
  result.value = null
  error.value = ''
  validationError.value = ''
  if (scope.value === 'user' && !selectedUser.value) {
    validationError.value = '请先搜索并选择要查看的用户。'
    return
  }
  if (!startDate.value || !endDate.value || startDate.value > endDate.value) {
    validationError.value = '请选择有效的日期范围，开始日期不能晚于结束日期。'
    return
  }
  appliedStart.value = startDate.value
  appliedEnd.value = endDate.value
  await loadPage(1)
}

function cancelExport() {
  exportController?.abort()
  exporting.value = false
  exportError.value = ''
}

async function exportExcel() {
  if (!canExport.value) return
  const request = new AbortController()
  exportController = request
  exporting.value = true
  exportError.value = ''
  const userId = scope.value === 'user' ? selectedUser.value?.id : undefined
  const start = appliedStart.value
  const end = appliedEnd.value
  try {
    const blob = await exportAdminUserConsumption(userId, { startDate: start, endDate: end, mode: mode.value, signal: request.signal })
    if (request.signal.aborted) return
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `模型调用与消耗_${userId === undefined ? '全部用户' : `用户${userId}`}_${start}_${end}.xlsx`
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (err) {
    if (!request.signal.aborted) exportError.value = err instanceof Error ? err.message : '积分消耗导出失败，请重试'
  } finally {
    if (!request.signal.aborted) exporting.value = false
  }
}

async function loadPage(nextPage: number) {
  controller?.abort()
  const request = new AbortController()
  controller = request
  page.value = nextPage
  loading.value = true
  result.value = null
  error.value = ''
  try {
    const data = await fetchAdminUserConsumption(scope.value === 'user' ? selectedUser.value?.id : undefined, {
      startDate: appliedStart.value, endDate: appliedEnd.value, mode: mode.value, page: nextPage, pageSize, signal: request.signal,
    })
    if (request.signal.aborted) return
    if (mode.value === 'usage' && data.report_mode !== 'usage') throw new Error('当前后端暂不支持全部调用记录，请切换“成功消耗”查看，或更新管理后台服务后重试。')
    result.value = data
  } catch (err) {
    if (!request.signal.aborted) error.value = err instanceof Error ? err.message : '积分消耗加载失败'
  } finally {
    if (!request.signal.aborted) loading.value = false
  }
}

function taskTypeLabel(type: string) {
  const labels: Record<string, string> = {
    text_to_image: '文生图', image_to_image: '图生图', text_to_video: '文生视频',
    image_to_video: '图生视频', video_to_video: '视频生成', text_to_audio: '音频生成',
    text_to_speech: '语音合成', text_to_text: '文本生成', image_edit: '图片编辑',
  }
  return labels[type] || type
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.stopPropagation(); emit('close'); return }
  if (event.key !== 'Tab' || !dialog.value) return
  const controls = Array.from(dialog.value.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), select:not(:disabled)'))
  const first = controls[0]
  const last = controls[controls.length - 1]
  if (event.shiftKey && (document.activeElement === first || document.activeElement === dialog.value)) {
    event.preventDefault(); last?.focus()
  } else if (!event.shiftKey && (document.activeElement === last || document.activeElement === dialog.value)) {
    event.preventDefault(); first?.focus()
  }
}

onMounted(() => {
  previousFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null
  dialog.value?.focus()
  selectPreset('month')
  if (scope.value === 'user') void searchUsers(1)
})
onBeforeUnmount(() => { controller?.abort(); userController?.abort(); exportController?.abort(); previousFocus?.focus() })
</script>

<style scoped>
.consumption-mask { z-index: 3100; }
.consumption-dialog { width: min(900px, calc(100vw - 56px)); grid-template-columns: minmax(0, 1fr); outline: none; }
.consumption-dialog > * { min-width: 0; }
.consumption-filter { border: 1px solid #29292c; border-radius: 12px; padding: 16px; background: #101011; }
.consumption-user-picker { display: grid; gap: 10px; margin-bottom: 16px; padding-bottom: 16px; border-bottom: 1px solid #29292c; }
.consumption-user-search { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 8px; }
.consumption-user-picker .admin-field { margin: 0; }
.consumption-user-pages { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; color: #8e8e93; font-size: 10px; }
.consumption-user-pages > span { margin-right: auto; }
.consumption-filter-head, .consumption-detail-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
.consumption-filter-head strong { color: #d1d1d6; font-size: 12px; }
.consumption-filter-head span { min-width: 0; overflow-wrap: anywhere; text-align: right; }
.consumption-filter-head span, .consumption-detail-head span, .consumption-range, .consumption-footnote, .consumption-filter-note { color: #8e8e93; font-size: 11px; line-height: 1.6; }
.consumption-presets { display: flex; flex-wrap: wrap; gap: 8px; margin: 14px 0 10px; }
.consumption-presets button { border: 1px solid #343438; border-radius: 8px; padding: 7px 14px; color: #aeaeb2; background: #19191b; font-size: 11px; cursor: pointer; }
.consumption-presets button.active { border-color: rgba(10,132,255,.6); color: #7dc0ff; background: rgba(10,132,255,.12); }
.consumption-date-form { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr) auto; align-items: end; gap: 12px; }
.consumption-date-form label { margin: 0; }
.consumption-date-form input { color-scheme: dark; }
.consumption-date-form .primary-btn { min-height: 40px; }
.consumption-date-separator { padding-bottom: 13px; color: #77777c; font-size: 11px; }
.consumption-filter-note { margin: 10px 0 0; color: #ffb340; }
.consumption-range { margin: 12px 0 10px; }
.consumption-metrics { display: grid; grid-template-columns: 1.3fr 1fr; gap: 12px; }
.consumption-metrics > div { display: grid; gap: 8px; border: 1px solid #29292c; border-radius: 12px; padding: 18px; background: #151516; }
.consumption-metrics span { color: #aeaeb2; font-size: 11px; }
.consumption-metrics strong { color: #f5f5f7; font-size: 28px; font-variant-numeric: tabular-nums; }
.consumption-metrics > div:first-child strong { color: #ff9a94; }
.consumption-metrics small { margin-left: 8px; color: #8e8e93; font-size: 11px; font-weight: 400; }
.consumption-metrics p { margin: 0; color: #77777c; font-size: 10px; }
.consumption-detail-head { margin: 22px 0 10px; }
.consumption-detail-head h4 { margin: 0; font-size: 13px; }
.consumption-export { display: inline-flex; align-items: center; gap: 6px; flex-shrink: 0; }
.consumption-export svg { width: 14px; height: 14px; }
.consumption-export:disabled { opacity: .45; cursor: not-allowed; }
.consumption-table-wrap { overflow-x: auto; border: 1px solid #29292c; border-radius: 12px; }
.consumption-table { min-width: 760px; }
.consumption-table th, .consumption-table td { padding: 12px; }
.consumption-table td strong { display: block; max-width: 280px; overflow-wrap: anywhere; color: #d1d1d6; font-size: 11px; font-weight: 500; }
.consumption-table td small { display: block; margin-top: 5px; color: #8e8e93; font-size: 10px; }
.consumption-table pre { max-width: 320px; max-height: 220px; overflow: auto; white-space: pre-wrap; overflow-wrap: anywhere; }
.consumption-table details { max-width: 320px; overflow-wrap: anywhere; }
.consumption-task-no { max-width: 280px; overflow-wrap: anywhere; }
.consumption-time { white-space: nowrap; font-size: 11px; }
.consumption-table th:last-child, .consumption-amount { text-align: right; white-space: nowrap; }
.consumption-amount { color: #ff9a94; font-weight: 650; font-variant-numeric: tabular-nums; }
.consumption-state { display: grid; min-height: 180px; place-content: center; justify-items: center; gap: 10px; border: 1px dashed #303034; border-radius: 12px; padding: 20px; color: #8e8e93; font-size: 12px; text-align: center; }
.consumption-state p { margin: 0; font-size: 11px; }
.consumption-state strong { color: #d1d1d6; font-weight: 500; }
.consumption-pagination { justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.consumption-pagination > div { display: flex; align-items: center; gap: 12px; }
.consumption-footnote { margin: 12px 0 0; border-top: 1px solid #29292c; padding-top: 14px; font-size: 10px; }
@media (max-width: 760px) {
  .consumption-dialog { width: calc(100vw - 28px); padding: 16px; }
  .consumption-filter-head { align-items: flex-start; flex-direction: column; gap: 4px; }
  .consumption-filter-head span { text-align: left; }
  .consumption-date-form { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .consumption-date-separator { display: none; }
  .consumption-date-form .primary-btn { grid-column: 1 / -1; }
  .consumption-metrics { grid-template-columns: 1fr; }
  .consumption-metrics > div { padding: 14px; }
  .consumption-detail-head { align-items: flex-start; flex-wrap: wrap; }
}
</style>
