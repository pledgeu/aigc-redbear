<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">AI 服务</p>
        <h1>服务商管理</h1>
        <p class="page-description">管理模型供应渠道、服务类型与启用状态</p>
      </div>
      <button class="primary-btn" type="button" @click="onCreate">
        <CirclePlus />
        <span>新增服务商</span>
      </button>
    </header>

    <AdminMetricStrip :items="pageMetrics" />
    <p><router-link class="ghost-btn" to="/biz/provider-balances">供应商余额看板</router-link> <router-link class="ghost-btn" to="/biz/provider-usage">查看服务商积分消耗与人民币成本</router-link></p>

    <div class="admin-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead>
          <tr>
            <th>服务商编码</th>
            <th>名称</th>
            <th>类型</th>
            <th>状态</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="provider in rows" :key="provider.code">
            <td class="cell">{{ provider.code }}</td>
            <td class="cell">{{ provider.name }}</td>
            <td class="cell">{{ provider.provider_type }}</td>
            <td>
              <span class="badge" :class="provider.enabled ? 'badge--enabled' : 'badge--neutral'">
                {{ provider.enabled ? '启用' : '禁用' }}
              </span>
            </td>
            <td>
              <button class="ghost-btn" type="button" @click="onEdit(provider)">编辑</button>
              <button class="ghost-btn" type="button" @click="onToggle(provider)">
                {{ provider.enabled ? '禁用' : '启用' }}
              </button>
              <button class="ghost-btn danger" type="button" @click="onDelete(provider)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
      <AdminState v-else :loading="loading" :not-found="notFound" :error="error" />
    </div>

    <div v-if="rows.length && !notFound && totalPages > 1" class="pagination-bar">
      <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button>
      <span>第 {{ page }} / {{ totalPages }} 页 · 共 {{ total }} 条</span>
      <button :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button>
    </div>

    <Transition name="toast">
      <div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'">
        <span>{{ toast.text }}</span>
      </div>
    </Transition>

    <div v-if="formOpen" class="admin-modal-mask" @click.self="formOpen = false">
      <form class="admin-modal" @submit.prevent="submit">
        <h3>{{ editingCode ? '编辑服务商' : '新增服务商' }}</h3>
        <label>编码 *</label>
        <input v-model.trim="form.code" required :disabled="!!editingCode" placeholder="如 sts" />
        <label>名称 *</label>
        <input v-model.trim="form.name" required placeholder="服务商名称" />
        <label>类型</label>
        <input v-model.trim="form.provider_type" placeholder="如 video / image" />
        <div class="admin-modal-actions">
          <button class="ghost-btn" type="button" @click="formOpen = false">取消</button>
          <button class="primary-btn" type="submit" :disabled="submitting">保存</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { CirclePlus } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminList, useAdminToast } from '../composables/useAdminList'
import {
  createProvider,
  deleteProvider,
  fetchAdminProviders,
  toggleProvider,
  updateProvider,
  type AdminAiProvider,
} from '../api/admin'

const {
  rows,
  total,
  totalPages,
  page,
  loading,
  notFound,
  error,
  search,
  changePage,
} = useAdminList((params) => fetchAdminProviders(params))
const { toast, show } = useAdminToast()

const pageMetrics = computed(() => [
  { label: '服务商总数', value: total.value.toLocaleString(), hint: '已配置供应渠道', tone: 'blue' as const },
  { label: '本页正常', value: rows.value.filter((provider) => provider.enabled).length, hint: '允许模型调用', tone: 'green' as const },
  { label: '本页停用', value: rows.value.filter((provider) => !provider.enabled).length, hint: '已暂停服务', tone: 'red' as const },
  { label: '能力类型', value: new Set(rows.value.map((provider) => provider.provider_type).filter(Boolean)).size, hint: '本页服务类型', tone: 'amber' as const },
])

const formOpen = ref(false)
const editingCode = ref('')
const submitting = ref(false)
const form = reactive({
  code: '',
  name: '',
  provider_type: '',
})

function onCreate() {
  editingCode.value = ''
  form.code = ''
  form.name = ''
  form.provider_type = ''
  formOpen.value = true
}

function onEdit(provider: AdminAiProvider) {
  editingCode.value = provider.code
  form.code = provider.code
  form.name = provider.name
  form.provider_type = provider.provider_type === '—' ? '' : provider.provider_type
  formOpen.value = true
}

async function submit() {
  if (!form.code || !form.name) {
    show('warn', '请填写编码和名称')
    return
  }
  submitting.value = true
  try {
    const input = {
      code: form.code,
      name: form.name,
      provider_type: form.provider_type || undefined,
    }
    if (editingCode.value) {
      await updateProvider(editingCode.value, input)
    } else {
      await createProvider(input)
    }
    formOpen.value = false
    show('info', '保存成功')
    void search()
  } catch (err) {
    show('warn', err instanceof Error ? err.message : '保存失败')
  } finally {
    submitting.value = false
  }
}

async function onToggle(provider: AdminAiProvider) {
  try {
    await toggleProvider(provider.code)
    show('info', provider.enabled ? '已禁用' : '已启用')
    void search()
  } catch (err) {
    show('warn', err instanceof Error ? err.message : '操作失败')
  }
}

async function onDelete(provider: AdminAiProvider) {
  if (!window.confirm(`确定删除服务商「${provider.code}」吗？`)) return
  try {
    await deleteProvider(provider.code)
    show('info', '删除成功')
    void search()
  } catch (err) {
    show('warn', err instanceof Error ? err.message : '删除失败')
  }
}
</script>
