<template>
  <section class="storage-quota" :class="{ 'storage-quota--warning': usage && ratio >= 80 }" aria-label="云存储空间">
    <div class="storage-quota__heading"><strong>云存储空间</strong><button v-if="paymentsEnabled && preview && !usage?.is_unlimited" type="button" role="menuitem" @click="emit('upgrade')">升级扩容 <span aria-hidden="true">↗</span></button></div>
    <template v-if="usage">
      <div class="storage-quota__amount"><strong>{{ formatBytes(usage.used_bytes) }}</strong><span> / {{ usage.is_unlimited ? '无限制' : `${usage.limit_gb} GB` }}</span></div>
      <div v-if="!usage.is_unlimited" class="storage-quota__track" role="progressbar" aria-label="存储空间使用比例" :aria-valuenow="Math.min(100, Math.round(ratio))" :aria-valuetext="`${formatBytes(usage.used_bytes)} / ${usage.limit_gb} GB`" :aria-valuemin="0" :aria-valuemax="100"><span :style="{ width: `${Math.min(100, ratio)}%` }"></span></div>
      <p>{{ usage.is_unlimited ? '内部员工 · 无限制存储' : usage.is_full ? '空间已满，请清理文件后继续创作' : ratio >= 80 ? '空间即将用满，请及时清理文件' : `${usage.membership_label} · 图片、视频与上传文件共用` }}</p>
    </template>
    <p v-else-if="error" role="status">存储用量暂不可用 <button type="button" @click="load">重试</button></p>
    <p v-else role="status">正在读取存储用量…</p>
    <small v-if="preview">本地演示数据</small>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { createAuthClient } from './auth.js'
import { paymentsEnabled } from './environment.js'

type Usage = { used_bytes: number; limit_bytes: number | null; limit_gb: number | null; is_unlimited?: boolean; membership_label: string; is_full: boolean }
const props = defineProps<{ preview?: boolean }>()
const emit = defineEmits<{ upgrade: [] }>()
const usage = ref<Usage | null>(null)
const error = ref(false)
const ratio = computed(() => usage.value?.limit_bytes && !usage.value.is_unlimited ? usage.value.used_bytes / usage.value.limit_bytes * 100 : 0)
const client = createAuthClient()
let disposed = false
let loading = false
function formatBytes(bytes: number) {
  if (bytes === 0) return '0 GB'
  if (bytes < 1024 ** 2) return `${Math.max(1, Math.ceil(bytes / 1024))} KB`
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`
}
async function load() {
  if (loading || disposed) return
  loading = true
  error.value = false
  try {
    if (props.preview) {
      usage.value = { used_bytes: 1.28 * 1024 ** 3, limit_bytes: 5 * 1024 ** 3, limit_gb: 5, membership_label: '免费用户', is_full: false }
      return
    }
    const response = await client.fetch('/api/files/storage')
    const payload = await response.json()
    const value = payload?.data ?? payload
    if (!response.ok || payload?.success === false || !Number.isFinite(value?.used_bytes) || !(value?.is_unlimited === true || value?.limit_bytes > 0)) throw new Error('Invalid storage usage')
    if (!disposed) usage.value = value
  } catch {
    if (!disposed) { usage.value = null; error.value = true }
  } finally { loading = false }
}
onMounted(() => {
  void load()
  window.addEventListener('focus', load)
  window.addEventListener('hidata:points-updated', load)
  window.addEventListener('hidata:storage-updated', load)
})
onBeforeUnmount(() => {
  disposed = true
  window.removeEventListener('focus', load)
  window.removeEventListener('hidata:points-updated', load)
  window.removeEventListener('hidata:storage-updated', load)
})
</script>

<style scoped>
.storage-quota { margin: 8px 0 12px; padding: 14px; border: 1px solid color-mix(in srgb, currentColor 12%, transparent); border-radius: 12px; background: color-mix(in srgb, #9e75ee 7%, transparent); color: inherit; text-align: left; }
.storage-quota__heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.storage-quota__heading strong { font-size: 12px; font-weight: 600; }
.storage-quota button { width: auto !important; min-height: 0 !important; padding: 2px 0 !important; border: 0 !important; border-radius: 0 !important; background: transparent !important; color: #9673df !important; font: inherit; font-size: 11px !important; cursor: pointer; white-space: nowrap; }
.storage-quota button:focus-visible { outline: 2px solid #9673df; outline-offset: 3px; }
.storage-quota__amount { margin: 16px 0 10px; font-variant-numeric: tabular-nums; }
.storage-quota__amount strong { font-size: 18px; font-weight: 650; }
.storage-quota__amount > span { font-size: 12px; opacity: .6; }
.storage-quota__track { height: 5px; overflow: hidden; border-radius: 6px; background: color-mix(in srgb, currentColor 10%, transparent); }
.storage-quota__track > span { display: block; height: 100%; border-radius: inherit; background: linear-gradient(90deg, #9271e5, #c1a6f4); }
.storage-quota--warning .storage-quota__track > span { background: #e29b39; }
.storage-quota p { margin: 9px 0 0; font-size: 11px; line-height: 1.6; opacity: .7; }
.storage-quota > small { display: block; margin-top: 6px; font-size: 10px; opacity: .6; }
</style>
