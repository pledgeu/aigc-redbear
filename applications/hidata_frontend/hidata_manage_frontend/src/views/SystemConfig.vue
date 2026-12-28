<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">系统</p>
        <h1>系统配置</h1>
        <p class="page-description">集中维护平台运行参数与功能开关</p>
      </div>
      <button class="primary-btn" type="button" :disabled="loading || saving || readingQr" @click="onSave">
        <Check />
        <span>{{ saving ? '保存中…' : '保存配置' }}</span>
      </button>
    </header>

    <AdminMetricStrip :items="pageMetrics" />

    <div class="admin-toolbar">
      <span v-if="error" class="state-message failed" style="display: inline-flex; align-items: center; gap: 8px">
        {{ error }}
      </span>
    </div>

    <div v-if="notFound" class="admin-panel">
      <AdminState :loading="false" :not-found="true" :error="''" />
    </div>
    <div v-else-if="loading" class="admin-panel">
      <AdminState :loading="true" :not-found="false" :error="''" />
    </div>
    <div v-else class="admin-panel">
      <section class="group-qr">
        <h2>联系我们 · 微信群二维码</h2>
        <label>选择群二维码图片（PNG / JPEG，最大 512 KB）
          <input type="file" accept="image/png,image/jpeg" :disabled="saving || readingQr" @change="selectGroupQr" />
        </label>
        <img v-if="groupQr" :src="groupQr" alt="微信群二维码预览" width="136" />
        <button v-if="groupQr" type="button" class="ghost-btn" :disabled="saving || readingQr" @click="groupQr = ''">移除群码</button>
      </section>
      <table class="admin-table">
        <thead>
          <tr>
            <th style="width: 220px">配置键</th>
            <th>当前值</th>
            <th>说明</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in configs" :key="item.key">
            <td class="cell"><code style="font-weight: 700">{{ item.key }}</code></td>
            <td>
              <input
                v-model="item.value"
                class="config-input"
                type="text"
                :placeholder="item.description"
              />
            </td>
            <td class="cell" style="color: #667085">{{ item.description }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <Transition name="toast">
      <div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'">
        <span>{{ toast.text }}</span>
      </div>
    </Transition>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Check } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminToast, isNotFound } from '../composables/useAdminList'
import { fetchAdminConfigs, saveAdminConfig, type AdminConfig } from '../api/admin'

const configs = ref<AdminConfig[]>([])
const qrKey = 'contact.wechat_group_qr'
const groupQr = ref('')
const readingQr = ref(false)
const savedQr = ref('')
const initialValues = new Map<string, string>()
const loading = ref(true)
const saving = ref(false)
const notFound = ref(false)
const error = ref('')

const pageMetrics = computed(() => [
  { label: '配置总数', value: configs.value.length, hint: '当前有效配置项', tone: 'blue' as const },
  { label: '已设置', value: configs.value.filter((item) => item.value !== '').length, hint: '已有明确配置值', tone: 'green' as const },
  { label: '待补充', value: configs.value.filter((item) => item.value === '').length, hint: '当前值为空', tone: 'amber' as const },
  { label: '配置状态', value: error.value ? '异常' : loading.value ? '同步中' : '正常', hint: '管理接口连接状态', tone: (error.value ? 'red' : 'green') as 'red' | 'green' },
])

async function load() {
  loading.value = true
  notFound.value = false
  error.value = ''
  try {
    const items = await fetchAdminConfigs()
    savedQr.value = items.find(item => item.key === qrKey)?.value || ''
    groupQr.value = savedQr.value
    configs.value = items.filter(item => item.key !== qrKey)
    initialValues.clear()
    configs.value.forEach(item => initialValues.set(item.key, item.value))
  } catch (err) {
    if (isNotFound(err)) {
      notFound.value = true
    } else {
      error.value = err instanceof Error ? err.message : '系统配置加载失败'
    }
  } finally {
    loading.value = false
  }
}

void load()

const { toast, show } = useAdminToast()

function selectGroupQr(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 512 * 1024) {
    show('warn', '请选择不超过 512 KB 的 PNG 或 JPEG 图片')
    return
  }
  const reader = new FileReader()
  readingQr.value = true
  reader.onloadend = () => { readingQr.value = false }
  reader.onload = () => { groupQr.value = String(reader.result) }
  reader.onerror = () => show('warn', '图片读取失败，请重新选择')
  reader.readAsDataURL(file)
}

async function onSave() {
  saving.value = true
  try {
    if (groupQr.value !== savedQr.value) {
      await saveAdminConfig(qrKey, groupQr.value)
      savedQr.value = groupQr.value
    }
    for (const item of configs.value.filter(item => item.value !== initialValues.get(item.key))) {
      await saveAdminConfig(item.key, item.value)
    }
    show('info', '配置已保存')
    await load()
  } catch (err) {
    show('warn', err instanceof Error ? err.message : '保存配置失败')
  } finally {
    saving.value = false
  }
}
</script>

<style scoped>
.group-qr { display: grid; justify-items: start; gap: 12px; margin-bottom: 24px; }
.group-qr input { display: block; margin-top: 8px; }

.config-input {
  width: 100%;
  max-width: 420px;
  height: 38px;
  border: 1px solid #303034;
  border-radius: 8px;
  padding: 0 12px;
  color: #f5f5f7;
  background: #171719;
  outline: none;
}

.config-input:focus { border-color: #0a84ff; box-shadow: 0 0 0 3px rgba(10,132,255,.13); }
</style>
