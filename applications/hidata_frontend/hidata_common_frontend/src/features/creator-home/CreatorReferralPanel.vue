<template>
  <p v-if="loading" class="creator-modal-description" role="status">正在加载邀请信息…</p>
  <p v-else-if="error" role="alert">{{ error }} <button class="creator-outline-button" @click="load">重试</button></p>
  <section v-else-if="summary" class="referral-panel">
    <dl class="referral-stats">
      <div><dt>已邀请好友</dt><dd>{{ summary.invited_count }} <small>人</small></dd></div>
    </dl>
    <label for="personal-invite-link">专属邀请链接</label>
    <input id="personal-invite-link" ref="linkInput" :value="link" readonly @focus="linkInput?.select()" />
    <button class="creator-primary-button" @click="copyLink">复制邀请链接</button>
    <p class="referral-code">我的邀请码 <strong>{{ summary.code }}</strong></p>
    <p class="rule">好友通过邀请链接注册后，将计入已邀请人数。</p>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { authFetch } from '../../shared/api/auth'

type Summary = { code: string; invited_count: number; earned_points: number; pending_commission_amount?: string }
const summary = ref<Summary>()
const loading = ref(true)
const error = ref('')
const linkInput = ref<HTMLInputElement>()
const link = computed(() => {
  return new URL(`/login/${encodeURIComponent(summary.value?.code || '')}`, window.location.origin).href
})
async function load() {
  loading.value = true
  error.value = ''
  try {
    const response = await authFetch('/api/referral/personal/summary', { cache: 'no-store' })
    const payload = await response.json()
    if (!response.ok || !payload.success) throw new Error(payload.message || '邀请信息加载失败')
    summary.value = payload.data
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '邀请信息加载失败'
  } finally { loading.value = false }
}
async function copyLink() {
  try {
    await navigator.clipboard.writeText(link.value)
    ElMessage.success('邀请链接已复制')
  } catch {
    linkInput.value?.focus()
    linkInput.value?.select()
    ElMessage.info('请复制已选中的邀请链接')
  }
}
onMounted(load)
</script>

<style scoped>
.referral-panel { display: grid; gap: 12px; }
.referral-stats { display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px; margin: 0 0 8px; }
.referral-stats div { border-radius: 14px; background: var(--raised); padding: 16px; }
dt, small, .referral-code, .rule { color: var(--muted); font-size: 13px; }
dd { font-size: 25px; margin: 6px 0 0; }
input { min-width: 0; width: 100%; background: var(--raised); border: 1px solid var(--line); border-radius: 10px; padding: 12px; color: var(--text); }
.referral-code { overflow-wrap: anywhere; }
.referral-code strong { color: var(--text); margin-left: 6px; }
h3, p, ul { margin: 0; }
h3 { margin-top: 8px; font-size: 16px; }
ul { padding: 0; list-style: none; }
li { display: flex; justify-content: space-between; padding: 8px 0; border-bottom: 1px solid var(--line); }
.rule { line-height: 1.7; }
</style>
