<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">用户管理</p>
        <h1>用户管理</h1>
        <p class="page-description">点击账号查看详情，调整并发限制或积分</p>
      </div>
      <button class="refresh-btn" :disabled="loading" @click="search">
        <Refresh :class="{ spinning: loading }" />
        <span>刷新</span>
      </button>
    </header>

    <AdminMetricStrip :items="pageMetrics" />

    <div class="admin-toolbar">
      <label class="search-box">
        <Search />
        <input v-model.trim="keyword" type="search" aria-label="搜索账号、昵称、手机号、邮箱、推广公司或邀请码" placeholder="搜索账号、昵称、手机号、邮箱、推广公司或邀请码" @keyup.enter="search" />
      </label>
      <button class="ghost-btn" type="button" @click="openConsumption()">积分消耗统计</button>
      <button class="primary-btn" type="button" @click="onInvite">
        <CirclePlus />
        <span>邀请用户</span>
      </button>
    </div>

    <div class="admin-panel user-table-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead>
          <tr>
            <th>ID</th><th>账号</th><th>昵称</th><th>手机号</th><th>角色</th><th>注册来源</th><th>积分余额</th><th>状态</th><th>最后登录</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="user in rows" :key="user.id">
            <td>#{{ user.id }}</td>
            <td class="cell"><button type="button" class="account-link" @click="onView(user)">{{ user.account }}</button></td>
            <td class="cell">{{ user.username || '—' }}</td>
            <td class="cell">{{ user.phone || '—' }}</td>
            <td>{{ roleLabel(user.role) }}</td>
            <td><span class="badge" :class="user.registration_source === 'company' ? 'badge--active' : 'badge--muted'">{{ sourceLabel(user) }}</span><small v-if="user.referral_company" class="referral-company">{{ user.referral_company }}</small></td>
            <td class="points-value">{{ Number(user.points_balance || 0).toLocaleString() }}</td>
            <td><span class="badge" :class="user.disabled ? 'badge--disabled' : 'badge--enabled'">{{ user.disabled ? '已禁用' : '正常' }}</span></td>
            <td class="cell">{{ user.last_login_at || '—' }}</td>
            <td class="admin-row-actions">
              <button class="ghost-btn" type="button" @click="onView(user)">查看详情</button>
              <button class="ghost-btn" type="button" @click="loginIpTarget = user">最后登录 IP</button>
              <button class="ghost-btn" type="button" @click="openConsumption(user)">积分消耗</button>
              <button class="ghost-btn" type="button" @click="onResetPassword(user)">修改密码</button>
              <button class="ghost-btn" type="button" @click="onUnlockLogin(user)">解锁登录</button>
              <button class="ghost-btn danger" type="button" @click="onToggle(user)">{{ user.disabled ? '启用' : '禁用' }}</button>
            </td>
          </tr>
        </tbody>
      </table>
      <AdminState v-else :loading="loading" :not-found="notFound" :error="error" />
    </div>

    <div v-if="totalPages > 1" class="pagination-bar">
      <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button>
      <span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 条</span>
      <button :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button>
    </div>

    <Transition name="toast">
      <div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'"><span>{{ toast.text }}</span></div>
    </Transition>

    <div v-if="inviteOpen" class="admin-modal-mask" @click.self="closeInvite">
      <form class="admin-modal admin-modal--wide" @submit.prevent="submitInvite">
        <div class="admin-modal-head">
          <div><p class="eyebrow">创建平台账号</p><h3>邀请新用户</h3><p>设置可直接交付给用户的登录账号与临时密码。</p></div>
          <button class="modal-close" type="button" aria-label="关闭" @click="closeInvite">×</button>
        </div>
        <div class="admin-form-grid" :inert="submitting">
          <div class="admin-field"><label>登录账号 *</label><input v-model.trim="inviteForm.account" required minlength="3" maxlength="100" autocomplete="off" placeholder="请输入唯一登录账号" /><small>账号需为 3 至 100 个字符，邮箱账号请由用户自行验证注册。</small></div>
          <div class="admin-field"><label>显示昵称</label><input v-model.trim="inviteForm.username" maxlength="50" placeholder="未填写时使用登录账号前 50 个字符" /></div>
          <div class="admin-field admin-field--full">
            <label>临时密码 *</label>
            <div class="admin-input-action">
              <input v-model="inviteForm.temporary_password" :type="showPassword ? 'text' : 'password'" required minlength="8" maxlength="128" autocomplete="new-password" placeholder="至少 8 位，建议包含大小写、数字与符号" />
              <button class="ghost-btn" type="button" @click="showPassword = !showPassword">{{ showPassword ? '隐藏' : '显示' }}</button>
              <button class="ghost-btn" type="button" @click="generateTemporaryPassword">生成</button>
            </div>
            <small>请安全地把临时密码交给用户；系统不会在创建后再次显示密码。</small>
          </div>
          <div class="admin-field"><label>邮箱</label><input v-model.trim="inviteForm.email" type="email" maxlength="100" placeholder="user@example.com" /></div>
          <div class="admin-field"><label>角色</label><select v-model="inviteForm.role"><option value="user">普通用户</option><option value="admin">管理员</option></select></div>
          <div class="admin-field"><label>初始积分</label><input v-model.number="inviteForm.initial_points" type="number" min="0" step="1" placeholder="0" /></div>
        </div>
        <p v-if="inviteError" class="admin-form-error">{{ inviteError }}</p>
        <div class="admin-modal-actions">
          <button class="ghost-btn" type="button" :disabled="submitting" @click="closeInvite">取消</button>
          <button class="primary-btn" type="submit" :disabled="!canInvite || submitting">{{ submitting ? '邀请中…' : '创建并邀请' }}</button>
        </div>
      </form>
    </div>

    <div v-if="detailOpen" class="admin-modal-mask" @click.self="closeDetail">
      <article class="admin-modal admin-modal--detail" role="dialog" aria-modal="true" aria-label="用户详情">
        <div class="admin-modal-head">
          <div><p class="eyebrow">用户档案</p><h3>{{ detailUser?.username || detailUser?.account || '用户详情' }}</h3><p>{{ detailUser?.account || '正在读取账号信息' }}</p></div>
          <button class="modal-close" type="button" aria-label="关闭" :disabled="adjusting || savingLimits" @click="closeDetail">×</button>
        </div>
        <div v-if="detailLoading" class="admin-detail-sync">正在同步资料与最近积分流水…</div>
        <p v-if="detailError" class="admin-form-error">{{ detailError }}</p>
        <template v-if="detailUser">
          <div class="user-detail-summary">
            <div class="user-detail-avatar">{{ userInitial(detailUser) }}</div>
            <div class="user-detail-identity"><strong>{{ detailUser.username || detailUser.account }}</strong><span>#{{ detailUser.id }} · {{ roleLabel(detailUser.role) }}</span></div>
            <div class="user-detail-balance"><small>可用积分</small><strong>{{ Number(detailUser.points_balance || 0).toLocaleString() }}</strong><span>冻结 {{ Number(detailUser.frozen_points || 0).toLocaleString() }}</span></div>
          </div>
          <UserLimits
            v-if="!detailLoading && !detailError && !detailUser.disabled"
            :key="detailUser.id"
            :user-id="detailUser.id"
            @saving="savingLimits = $event"
          />
          <div class="user-points-overview" aria-label="用户累计积分统计">
            <div>
              <span>累计充值积分</span>
              <strong>{{ Number(detailUser.total_recharged_points || 0).toLocaleString() }}</strong>
              <small>{{ Number(detailUser.recharge_transaction_count || 0).toLocaleString() }} 笔已到账充值</small>
            </div>
            <div>
              <span>累计消耗积分</span>
              <strong>{{ Number(detailUser.total_consumed_points || 0).toLocaleString() }}</strong>
              <small>{{ Number(detailUser.consumed_task_count || 0).toLocaleString() }} 个成功任务实际结算</small>
              <button class="ghost-btn" type="button" @click="openConsumption(detailUser)">模型调用 / 参数 / 导出 Excel →</button>
            </div>
          </div>
          <dl class="user-detail-grid">
            <div><dt>注册来源</dt><dd>{{ sourceLabel(detailUser) }}</dd></div>
            <div><dt>推广公司</dt><dd>{{ detailUser.referral_company || '—' }}</dd></div>
            <div><dt>注册邀请码</dt><dd>{{ detailUser.referral_code || '未记录' }}</dd></div>
            <div><dt>推广归属账户</dt><dd>{{ detailUser.referral_recipient_user_id ? `#${detailUser.referral_recipient_user_id}` : '—' }}</dd></div>
            <div><dt>公司绑定时间</dt><dd>{{ detailUser.referral_bound_at ? new Date(detailUser.referral_bound_at).toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }) : '—' }}</dd></div>
            <div><dt>邮箱</dt><dd>{{ detailUser.email || '—' }}</dd></div><div><dt>手机号</dt><dd>{{ detailUser.phone || '—' }}</dd></div>
            <div><dt>公司</dt><dd>{{ detailUser.company || '—' }}</dd></div><div><dt>账号状态</dt><dd>{{ detailUser.disabled ? '已禁用' : '正常' }}</dd></div>
            <div><dt>创建时间</dt><dd>{{ detailUser.created_at || '—' }}</dd></div><div><dt>最后登录</dt><dd>{{ detailUser.last_login_at || '—' }}</dd></div>
          </dl>
          <section v-if="!detailLoading && !detailError" class="points-adjust-card">
            <div class="section-heading"><div><h4>调整用户积分</h4><p>输入需要增加或扣减的积分，提交后立即更新余额并记录流水。</p></div><span class="balance-preview" :class="adjustForm.direction">调整后 {{ projectedBalance.toLocaleString() }}</span></div>
            <div class="points-quick-actions" :inert="adjusting">
              <button v-for="value in [100, 500, 1000]" :key="value" type="button" @click="setQuickAdjustment('add', value)">+{{ value }}</button>
              <button v-for="value in [100, 500, 1000]" :key="`minus-${value}`" type="button" @click="setQuickAdjustment('subtract', value)">-{{ value }}</button>
            </div>
            <form class="points-adjust-form" :inert="adjusting" :aria-busy="adjusting" @submit.prevent="submitAdjustment">
              <div class="adjust-direction" role="group" aria-label="积分调整方向"><button type="button" :class="{ active: adjustForm.direction === 'add' }" @click="adjustForm.direction = 'add'">增加</button><button type="button" :class="{ active: adjustForm.direction === 'subtract' }" @click="adjustForm.direction = 'subtract'">扣减</button></div>
              <input v-model.number="adjustForm.amount" type="number" min="1" step="1" placeholder="积分数量" />
              <input v-model.trim="adjustForm.reason" maxlength="200" placeholder="调整原因（必填）" />
              <button class="primary-btn" type="submit" :disabled="!canAdjust || adjusting">{{ adjusting ? '处理中…' : '确认调整' }}</button>
            </form>
            <p v-if="adjustError" class="admin-form-error" role="alert">{{ adjustError }}</p>
          </section>
          <section class="user-transactions">
            <div class="section-heading"><div><h4>最近积分流水</h4><p>展示最近 8 条积分变动记录</p></div></div>
            <div v-if="detailUser.recent_transactions.length" class="transaction-list">
              <div v-for="txn in detailUser.recent_transactions" :key="txn.id" class="transaction-row">
                <div>
                  <strong>{{ txn.reason || '积分调整' }}</strong>
                  <small>{{ txn.created_at || '—' }} · {{ txn.transaction_no || `#${txn.id}` }}</small>
                  <small v-if="txn.operator">操作管理员：{{ txn.operator.account }}（{{ txn.operator.username }} / ID {{ txn.operator.id }}）</small>
                  <small v-else-if="txn.transaction_type?.startsWith('admin_')">操作管理员：历史记录未记录</small>
                  <small v-if="txn.balance_before !== undefined">余额：{{ txn.balance_before }} → {{ txn.balance }}</small>
                </div>
                <div :class="txn.change >= 0 ? 'is-positive' : 'is-negative'"><strong>{{ txn.change >= 0 ? '+' : '' }}{{ txn.change.toLocaleString() }}</strong><small>余额 {{ txn.balance.toLocaleString() }}</small></div>
              </div>
            </div>
            <div v-else class="transaction-empty">暂无积分流水</div>
          </section>
        </template>
      </article>
    </div>

    <div v-if="loginIpTarget" class="admin-modal-mask" @click.self="loginIpTarget = null" @keydown.esc="loginIpTarget = null" @keydown.tab.prevent="focusLoginIpButton">
      <article class="admin-modal" role="dialog" aria-modal="true" aria-labelledby="login-ip-title">
        <div class="admin-modal-head">
          <div><p class="eyebrow">登录信息</p><h3 id="login-ip-title">最后登录 IP</h3><p>{{ loginIpTarget.account }}</p></div>
          <button ref="loginIpClose" class="modal-close" type="button" aria-label="关闭" @click="loginIpTarget = null">×</button>
        </div>
        <dl class="user-detail-grid login-ip-details">
          <div><dt>IP 地址</dt><dd>{{ loginIpTarget.last_login_ip || '暂无记录' }}</dd></div>
          <div><dt>最后登录时间</dt><dd>{{ loginIpTarget.last_login_at || '暂无记录' }}</dd></div>
        </dl>
        <p v-if="!loginIpTarget.last_login_ip" class="page-description">尚未记录该用户的登录 IP，下次成功登录后可查看。</p>
        <div class="admin-modal-actions"><button class="ghost-btn" type="button" @click="loginIpTarget = null">关闭</button></div>
      </article>
    </div>

    <UserConsumptionDialog v-if="consumptionOpen" :user="consumptionTarget" @close="consumptionOpen = false" />

    <div v-if="passwordOpen" class="admin-modal-mask" @click.self="closePassword">
      <form class="admin-modal" role="dialog" aria-modal="true" aria-label="修改用户密码" @submit.prevent="submitPasswordReset">
        <div class="admin-modal-head">
          <div><p class="eyebrow">账号安全</p><h3>修改密码</h3><p>为账号「{{ passwordTarget?.account }}」直接设置新密码，无需验证原密码。</p></div>
          <button class="modal-close" type="button" aria-label="关闭" @click="closePassword">×</button>
        </div>
        <div class="admin-field">
          <label>新密码 *</label>
          <div class="admin-input-action">
            <input v-model="passwordForm.newPassword" :type="passwordVisible ? 'text' : 'password'" required minlength="8" maxlength="128" autocomplete="new-password" placeholder="输入 8–128 位强密码" />
            <button class="ghost-btn" type="button" @click="passwordVisible = !passwordVisible">{{ passwordVisible ? '隐藏' : '显示' }}</button>
            <button class="ghost-btn" type="button" @click="generateResetPassword">生成</button>
          </div>
          <small :class="{ 'is-error': passwordForm.newPassword.length > 0 && !passwordStrong }">必须同时包含大写字母、小写字母、数字和特殊符号。</small>
        </div>
        <div class="admin-field">
          <label>确认新密码 *</label>
          <input v-model="passwordForm.confirmPassword" :type="passwordVisible ? 'text' : 'password'" required minlength="8" maxlength="128" autocomplete="new-password" placeholder="再次输入新密码" />
          <small v-if="passwordForm.confirmPassword && !passwordsMatch" class="is-error">两次输入的密码不一致。</small>
        </div>
        <p class="password-reset-warning">修改成功后，该用户的所有现有登录会话都会立即失效。</p>
        <p v-if="passwordError" class="admin-form-error">{{ passwordError }}</p>
        <div class="admin-modal-actions">
          <button class="ghost-btn" type="button" :disabled="passwordSubmitting" @click="closePassword">取消</button>
          <button class="primary-btn" type="submit" :disabled="!canResetPassword || passwordSubmitting">{{ passwordSubmitting ? '修改中…' : '确认修改' }}</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { unlockUserLogin } from '../api/login-security'

async function onUnlockLogin(user: AdminUser) {
  if (!window.confirm(`确认解除 ${user.account} 的登录冷却和封锁？`)) return
  try { await unlockUserLogin(user.id); show('info', '登录限制已解除') }
  catch (err) { show('warn', err instanceof Error ? err.message : '解锁失败') }
}

import { computed, reactive, ref, watch } from 'vue'
import { CirclePlus, Refresh, Search } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import UserConsumptionDialog from '../components/UserConsumptionDialog.vue'
import UserLimits from '../pages/open-platform/UserLimits.vue'
import { useAdminList, useAdminToast } from '../composables/useAdminList'
import { createPointAdjustment, fetchAdminUserDetail, fetchAdminUsers, inviteUser, resetUserPassword, toggleUser, type AdminUser, type AdminUserDetail } from '../api/admin'

const { rows, total, totalPages, page, keyword, loading, notFound, error, search, changePage } = useAdminList((params) => fetchAdminUsers(params))
const { toast, show } = useAdminToast()
const loginIpTarget = ref<AdminUser | null>(null)
const loginIpClose = ref<HTMLButtonElement | null>(null)
let loginIpTrigger: HTMLElement | null = null
watch(loginIpTarget, (user) => {
  if (user) {
    loginIpTrigger = document.activeElement instanceof HTMLElement ? document.activeElement : null
    loginIpClose.value?.focus()
  } else {
    loginIpTrigger?.focus()
  }
}, { flush: 'post' })
function focusLoginIpButton(event: KeyboardEvent) {
  const buttons = (event.currentTarget as HTMLElement).querySelectorAll<HTMLButtonElement>('button')
  const current = Array.from(buttons).indexOf(document.activeElement as HTMLButtonElement)
  buttons[(current + (event.shiftKey ? -1 : 1) + buttons.length) % buttons.length]?.focus()
}
function sourceLabel(user: AdminUser) {
  if (!user.registration_source) return '来源待更新'
  return user.registration_source === 'company' ? '公司邀请码' : user.registration_source === 'personal' ? '个人邀请码' : '未记录邀请码'
}
const consumptionOpen = ref(false)
const consumptionTarget = ref<AdminUser>()
function openConsumption(user?: AdminUser) {
  consumptionTarget.value = user
  consumptionOpen.value = true
}
const pageMetrics = computed(() => [
  { label: '用户总数', value: total.value.toLocaleString(), hint: '平台有效账号', tone: 'blue' as const },
  { label: '本页正常', value: rows.value.filter((user) => !user.disabled).length, hint: '当前可正常访问', tone: 'green' as const },
  { label: '本页已禁用', value: rows.value.filter((user) => user.disabled).length, hint: '已阻止登录', tone: 'red' as const },
  { label: '本页积分资产', value: rows.value.reduce((sum, user) => sum + Number(user.points_balance || 0), 0).toLocaleString(), hint: '用户可用积分合计', tone: 'amber' as const },
])

const inviteOpen = ref(false)
const submitting = ref(false)
const showPassword = ref(false)
const inviteError = ref('')
const inviteForm = reactive({ account: '', temporary_password: '', username: '', email: '', role: 'user' as 'user' | 'admin', initial_points: 0 })
const canInvite = computed(() => Array.from(inviteForm.account.trim()).length >= 3 && !inviteForm.account.includes('@')
  && Array.from(inviteForm.temporary_password).length >= 8 && Number.isSafeInteger(Number(inviteForm.initial_points || 0))
  && Number(inviteForm.initial_points || 0) >= 0)

function onInvite() {
  Object.assign(inviteForm, { account: '', temporary_password: '', username: '', email: '', role: 'user', initial_points: 0 })
  inviteError.value = ''
  showPassword.value = false
  inviteOpen.value = true
}
function closeInvite() { if (!submitting.value) inviteOpen.value = false }
function createStrongPassword() {
  const pools = ['ABCDEFGHJKLMNPQRSTUVWXYZ', 'abcdefghijkmnopqrstuvwxyz', '23456789', '!@#$%']
  const all = pools.join('')
  const pick = (chars: string) => { const number = new Uint32Array(1); window.crypto.getRandomValues(number); return chars[number[0] % chars.length] }
  const characters = pools.map(pick)
  while (characters.length < 14) characters.push(pick(all))
  for (let index = characters.length - 1; index > 0; index -= 1) {
    const number = new Uint32Array(1); window.crypto.getRandomValues(number); const swapIndex = number[0] % (index + 1)
    ;[characters[index], characters[swapIndex]] = [characters[swapIndex], characters[index]]
  }
  return characters.join('')
}
function generateTemporaryPassword() {
  inviteForm.temporary_password = createStrongPassword()
  showPassword.value = true
}
async function submitInvite() {
  if (submitting.value) return
  inviteError.value = ''
  if (!canInvite.value) { inviteError.value = '请填写登录账号与至少 8 位的临时密码。'; return }
  submitting.value = true
  try {
    await inviteUser({ account: inviteForm.account, temporary_password: inviteForm.temporary_password, username: inviteForm.username || undefined, email: inviteForm.email || undefined, role: inviteForm.role, initial_points: Number(inviteForm.initial_points || 0) })
    inviteOpen.value = false
    show('info', '用户已创建，请将临时密码安全地发送给用户')
    void search()
  } catch (err) { inviteError.value = err instanceof Error ? err.message : '邀请失败' } finally { submitting.value = false }
}

const detailOpen = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const detailUser = ref<AdminUserDetail | null>(null)
let detailRequestVersion = 0
const adjustForm = reactive({ direction: 'add' as 'add' | 'subtract', amount: 100, reason: '' })
const adjusting = ref(false)
const adjustPoints = createPointAdjustment()
const savingLimits = ref(false)
const adjustError = ref('')
const signedAdjustment = computed(() => adjustForm.direction === 'add' ? Number(adjustForm.amount || 0) : -Number(adjustForm.amount || 0))
const projectedBalance = computed(() => Math.max(0, Number(detailUser.value?.points_balance || 0) + signedAdjustment.value))
const canAdjust = computed(() => !!detailUser.value && !detailLoading.value && !detailError.value && Number.isSafeInteger(Number(adjustForm.amount)) && Number(adjustForm.amount) > 0 && adjustForm.reason.trim().length > 0 && Number(detailUser.value.points_balance || 0) + signedAdjustment.value >= 0)

async function onView(user: AdminUser) {
  const requestVersion = ++detailRequestVersion
  detailOpen.value = true; detailLoading.value = true; detailError.value = ''; adjustError.value = ''
  Object.assign(adjustForm, { direction: 'add', amount: 100, reason: '' })
  detailUser.value = {
    ...user,
    frozen_points: 0,
    total_recharged_points: 0,
    recharge_transaction_count: 0,
    total_consumed_points: 0,
    consumed_task_count: 0,
    recent_transactions: [],
  }
  try { const detail = await fetchAdminUserDetail(user.id); if (requestVersion === detailRequestVersion) detailUser.value = detail }
  catch (err) { if (requestVersion === detailRequestVersion) detailError.value = err instanceof Error ? err.message : '用户详情加载失败' }
  finally { if (requestVersion === detailRequestVersion) detailLoading.value = false }
}
function closeDetail() { if (!adjusting.value && !savingLimits.value) { detailRequestVersion += 1; detailOpen.value = false } }
function setQuickAdjustment(direction: 'add' | 'subtract', amount: number) { adjustForm.direction = direction; adjustForm.amount = amount }
async function submitAdjustment() {
  if (adjusting.value) return
  adjustError.value = ''
  if (!canAdjust.value || !detailUser.value) { adjustError.value = '请输入有效积分数量、填写调整原因，并确保扣减后余额不小于 0。'; return }
  adjusting.value = true
  try {
    const transaction = await adjustPoints({ account: detailUser.value.account, change_amount: signedAdjustment.value, reason: adjustForm.reason })
    if (transaction.replayed) {
      show('info', '该笔调整已入账，正在刷新最新余额')
      void search()
      await onView(detailUser.value)
      return
    }
    detailUser.value.points_balance = transaction.balance
    detailUser.value.recent_transactions = [transaction, ...detailUser.value.recent_transactions].slice(0, 8)
    const row = rows.value.find((item) => item.id === detailUser.value?.id)
    if (row) row.points_balance = transaction.balance
    show('info', `积分调整成功，当前余额 ${transaction.balance.toLocaleString()}`)
    adjustForm.reason = ''
  } catch (err) { adjustError.value = err instanceof Error ? err.message : '积分调整失败' } finally { adjusting.value = false }
}
async function onToggle(user: AdminUser) {
  const action = user.disabled ? '启用' : '禁用'
  if (!window.confirm(`确定${action}账号「${user.account}」吗？`)) return
  try { const result = await toggleUser(user.id); user.disabled = result.disabled; if (detailUser.value?.id === user.id) detailUser.value.disabled = result.disabled; show('info', `${action}成功`) }
  catch (err) { show('warn', err instanceof Error ? err.message : `${action}失败`) }
}

const passwordOpen = ref(false)
const passwordSubmitting = ref(false)
const passwordVisible = ref(false)
const passwordError = ref('')
const passwordTarget = ref<AdminUser | null>(null)
const passwordForm = reactive({ newPassword: '', confirmPassword: '' })
const passwordStrong = computed(() => passwordForm.newPassword.length >= 8
  && passwordForm.newPassword.length <= 128
  && /[a-z]/.test(passwordForm.newPassword)
  && /[A-Z]/.test(passwordForm.newPassword)
  && /\d/.test(passwordForm.newPassword)
  && /[^A-Za-z0-9]/.test(passwordForm.newPassword)
  && passwordForm.newPassword === passwordForm.newPassword.trim())
const passwordsMatch = computed(() => passwordForm.newPassword === passwordForm.confirmPassword)
const canResetPassword = computed(() => !!passwordTarget.value && passwordStrong.value && passwordsMatch.value)

function onResetPassword(user: AdminUser) {
  passwordTarget.value = user
  Object.assign(passwordForm, { newPassword: '', confirmPassword: '' })
  passwordError.value = ''
  passwordVisible.value = false
  passwordOpen.value = true
}
function closePassword() {
  if (!passwordSubmitting.value) {
    passwordOpen.value = false
    passwordTarget.value = null
  }
}
function generateResetPassword() {
  const generated = createStrongPassword()
  Object.assign(passwordForm, { newPassword: generated, confirmPassword: generated })
  passwordVisible.value = true
}
async function submitPasswordReset() {
  passwordError.value = ''
  if (!canResetPassword.value || !passwordTarget.value) {
    passwordError.value = '请输入符合要求且两次一致的新密码。'
    return
  }
  passwordSubmitting.value = true
  try {
    await resetUserPassword(passwordTarget.value.id, passwordForm.newPassword)
    const account = passwordTarget.value.account
    passwordOpen.value = false
    passwordTarget.value = null
    show('info', `账号「${account}」的密码已修改，现有会话已失效`)
  } catch (err) {
    passwordError.value = err instanceof Error ? err.message : '修改密码失败'
  } finally {
    passwordSubmitting.value = false
  }
}
function roleLabel(role: string) { return role === 'admin' ? '管理员' : '普通用户' }
function userInitial(user: AdminUser) { return (user.username || user.account || 'U').trim().slice(0, 1).toUpperCase() }
</script>

<style scoped>
.user-table-panel { overflow-x: auto; }
.account-link { border: 0; padding: 4px 0; color: #85c7ff; font: inherit; background: none; cursor: pointer; text-align: left; }
.account-link:hover, .account-link:focus-visible { text-decoration: underline; }
.admin-modal--detail { grid-template-columns: minmax(0, 1fr); }
.admin-modal-head, .user-detail-identity { overflow-wrap: anywhere; }
.login-ip-details { grid-template-columns: 1fr; }
.login-ip-details dd { font-size: 14px; white-space: normal; overflow-wrap: anywhere; }
</style>

<style scoped>
.referral-company { display: block; max-width: 180px; margin-top: 6px; overflow-wrap: anywhere; color: #aeaeb2; }
</style>
