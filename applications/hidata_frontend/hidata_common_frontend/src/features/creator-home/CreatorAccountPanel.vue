<template>
  <section class="account-security" aria-label="账号与安全">
    <div v-if="referral?.bound" class="account-referral-lock">
      <dt>邀请码</dt><dd>{{ referral.code || '无' }} <small>（已绑定，不可修改）</small></dd>
    </div>
    <form v-else-if="!loading" class="account-referral-bind" @submit.prevent="bindReferral">
      <label>填写邀请码<input v-model.trim="bindCode" maxlength="64" placeholder="请输入邀请码" :disabled="binding" /></label>
      <button class="creator-primary-button" type="submit" :disabled="binding || !bindCode">{{ binding ? '绑定中…' : '绑定邀请码' }}</button>
    </form>
    <dl class="creator-account-details">
      <div v-if="current"><dt>昵称</dt><dd>{{ current.username }}</dd></div>
      <div><dt>账号</dt><dd>{{ current?.needs_credentials ? '尚未设置' : current?.account }}</dd></div>
      <div v-if="current?.phone_masked"><dt>已验证手机号</dt><dd>{{ current.phone_masked }}</dd></div>
      <div v-if="current"><dt>用户 ID</dt><dd>{{ current.id }}</dd></div>
      <div v-if="current"><dt>可用积分</dt><dd>{{ current.point }}</dd></div>
    </dl>
    <p v-if="loading" role="status">正在读取账号信息…</p>
    <template v-else-if="current?.needs_credentials">
      <p>设置后即可使用账号和密码登录。</p>
      <form @submit.prevent="saveCredentials">
        <label>账号<input v-model.trim="form.account" autocomplete="username" placeholder="字母开头，3–50 位" maxlength="50" :disabled="saving" /></label>
        <label>密码<input v-model="form.password" type="password" autocomplete="new-password" placeholder="至少 6 位密码" maxlength="128" :disabled="saving" /></label>
        <label>确认密码<input v-model="form.confirm" type="password" autocomplete="new-password" placeholder="再次输入密码" maxlength="128" :disabled="saving" /></label>
        <button class="creator-primary-button" type="submit" :disabled="saving">{{ saving ? '正在保存…' : '设置账号和密码' }}</button>
      </form>
    </template>
    <p v-if="notice" class="account-security-notice" role="status">{{ notice }}</p>
  </section>
</template>

<script setup lang="ts">
import { onMounted, onBeforeUnmount, reactive, ref } from 'vue'
import { authFetch, fetchCurrentUser, saveAuthSession, type CurrentUser } from '../../shared/api/auth'
import { mockEnabled } from '@/shared/config/runtime'

const emit = defineEmits<{ updated: [user: CurrentUser] }>()
const current = ref<CurrentUser | null>(null)
const referral = ref<{ code: string; personal_code?: string; bound: boolean; company_name?: string }>()
const loading = ref(true)
const saving = ref(false)
const notice = ref('')
const bindCode = ref('')
const binding = ref(false)
const form = reactive({ account: '', password: '', confirm: '' })
let disposed = false
onBeforeUnmount(() => { disposed = true })
onMounted(async () => {
  try { const user = await fetchCurrentUser({ force: true }); if (!disposed) current.value = user }
  catch { if (!disposed) notice.value = '账号信息读取失败，请关闭后重新打开' }
  finally { if (!disposed) loading.value = false }
})
onMounted(async () => {
  if (mockEnabled) {
    try {
      const user = JSON.parse(localStorage.getItem('hidata:mock:registered-user') || 'null')
      referral.value = user?.referral_code ? { code: user.referral_code, bound: true, company_name: user.company_name } : undefined
    } catch { referral.value = undefined }
    return
  }
  try {
    const response = await authFetch('/api/referral/me', { cache: 'no-store' })
    const payload = await response.json()
    if (response.ok && payload.success && !disposed) referral.value = payload.data
  } catch { /* attribution is optional */ }
})
async function saveCredentials() {
  if (saving.value) return
  notice.value = ''
  if (!/^[A-Za-z][A-Za-z0-9_-]{2,49}$/.test(form.account)) { notice.value = '账号需以字母开头，可包含数字、下划线和短横线，长度为 3–50 位'; return }
  if (form.password.length < 6 || form.password.length > 128) { notice.value = '密码长度需要为 6–128 位'; return }
  if (form.password !== form.confirm) { notice.value = '两次输入的密码不一致'; return }
  saving.value = true
  try {
    const response = await authFetch('/api/auth/credentials', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ account: form.account, password: form.password }),
      signal: AbortSignal.timeout(20_000),
    })
    const result = await response.json().catch(() => { throw new Error('设置暂未完成，请稍后重试') })
    if (!response.ok || !result.success || !result.data?.authenticated || !result.data?.user) throw new Error(result.message || '设置暂未完成，请稍后重试')
    saveAuthSession(result.data.user)
    if (disposed) return
    current.value = result.data.user
    form.password = ''; form.confirm = ''
    notice.value = '账号和密码已设置。'
    emit('updated', result.data.user)
  } catch (error) {
    if (!disposed) notice.value = error instanceof TypeError || error instanceof DOMException
      ? '暂时无法连接账号服务，请稍后重试'
      : error instanceof Error ? error.message : '设置暂未完成，请稍后重试'
  }
  finally { if (!disposed) saving.value = false }
}
async function bindReferral() {
  if (binding.value || !bindCode.value) return
  binding.value = true
  notice.value = ''
  try {
    const response = await authFetch('/api/referral/bind', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ referral_code: bindCode.value }),
      signal: AbortSignal.timeout(20_000),
    })
    const result = await response.json().catch(() => ({}))
    if (!response.ok || !result.success) throw new Error(result.message || '邀请码绑定失败')
    if (disposed) return
    referral.value = { code: result.data.code, bound: true }
    bindCode.value = ''
    notice.value = '邀请码绑定成功。'
  } catch (error) {
    notice.value = error instanceof Error ? error.message : '邀请码绑定失败'
  } finally { binding.value = false }
}
</script>

<style scoped>
.account-security { color: inherit; font-size: 14px; line-height: 1.7; }
.account-security form { display: grid; gap: 16px; margin-top: 20px; }
.account-security label { display: grid; gap: 6px; }
.account-security input { box-sizing: border-box; width: 100%; padding: 12px; border: 1px solid var(--line, #7775); border-radius: 10px; background: var(--glass, #ffffff09); color: inherit; font: inherit; }
.account-security input:focus-visible { outline: 2px solid #bda77d; outline-offset: 2px; }
.account-security-notice { padding: 12px; border-radius: 10px; background: #bda77d12; }
.account-referral-lock { margin-bottom: 16px; padding: 12px; border: 1px solid var(--line, #7775); border-radius: 10px; }
.account-referral-lock dt { font-weight: 600; }
.account-referral-lock dd { margin: 3px 0; }
.account-security button:disabled { opacity: .6; cursor: wait; }
</style>
