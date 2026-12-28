<template>
  <section class="contact-panel">
    <p v-if="loading" role="status">正在加载微信群二维码…</p>
    <template v-else-if="image && !failed">
      <img :src="image" alt="官方微信群二维码" width="220" @error="failed = true" />
      <p>使用微信扫一扫，加入交流群</p>
    </template>
    <p v-else-if="failed" role="alert">群二维码加载失败。<button @click="load">重新加载</button></p>
    <p v-else>微信群二维码暂未发布。</p>
    <a v-if="supportEmail" :href="`mailto:${supportEmail}`">{{ supportEmail }}</a>
    <form class="ticket-form" @submit.prevent="submitTicket">
      <h3>在线提交问题单</h3>
      <input v-model.trim="ticket.subject" required maxlength="160" placeholder="问题标题">
      <textarea v-model.trim="ticket.description" required minlength="5" maxlength="10000" placeholder="请描述遇到的问题"></textarea>
      <select v-model="ticket.priority"><option value="normal">普通</option><option value="high">紧急</option><option value="urgent">非常紧急</option></select>
      <button :disabled="ticketLoading">{{ ticketLoading ? '提交中…' : '提交问题单' }}</button>
      <small v-if="ticketNotice" role="status">{{ ticketNotice }}</small>
    </form>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
const supportEmail = import.meta.env.VITE_SUPPORT_EMAIL?.trim()
const loading = ref(true)
const failed = ref(false)
const image = ref('')
const ticket = ref({ subject: '', description: '', priority: 'normal' })
const ticketLoading = ref(false)
const ticketNotice = ref('')
async function load() {
  loading.value = true
  failed.value = false
  try {
    const response = await fetch('/api/contact/wechat-group', { cache: 'no-store' })
    const payload = await response.json()
    if (!response.ok || !payload.success) throw new Error()
    image.value = payload.data.image
  } catch { failed.value = true }
  finally { loading.value = false }
}
onMounted(load)
async function submitTicket() {
  ticketLoading.value = true; ticketNotice.value = ''
  try {
    const response = await fetch('/api/support/tickets', { method: 'POST', credentials: 'include', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(ticket.value) })
    const payload = await response.json(); if (!response.ok || !payload.success) throw new Error(payload.message || '提交失败')
    ticket.value = { subject: '', description: '', priority: 'normal' }; ticketNotice.value = '问题单已提交，我们会尽快处理。'
  } catch (error) { ticketNotice.value = error instanceof Error ? error.message : '提交失败' }
  finally { ticketLoading.value = false }
}
</script>

<style scoped>
.contact-panel { display: grid; justify-items: center; text-align: center; gap: 14px; padding: 8px 0 16px; }
img { max-width: 100%; height: auto; padding: 8px; background: white; border-radius: 12px; }
p { margin: 0; line-height: 1.6; }
a, button { text-decoration: underline; color: var(--muted); }
.ticket-form{width:min(100%,480px);display:grid;gap:8px;text-align:left}.ticket-form input,.ticket-form textarea,.ticket-form select,.ticket-form button{padding:9px;border:1px solid #7775;border-radius:8px;background:transparent;color:inherit;font:inherit}.ticket-form textarea{min-height:90px;resize:vertical}.ticket-form h3{margin:18px 0 0}
</style>
