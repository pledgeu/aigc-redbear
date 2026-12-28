<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">AI 服务</p>
        <h1>服务商管理</h1>
        <p class="page-description">在服务器环境变量中配置 HiSpeed 密钥后，前往<router-link to="/ai/models">模型管理</router-link>同步可用模型。</p>
      </div>
      <a class="primary-btn" :href="hiSpeedDashboard" target="_blank" rel="noopener noreferrer">打开 HiSpeed 控制台 ↗</a>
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
              <button class="ghost-btn" type="button" @click="onToggle(provider)">
                {{ provider.enabled ? '禁用' : '启用' }}
              </button>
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
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { hiSpeedDashboard } from '../pages/provider-balances/providerPresentation'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminList, useAdminToast } from '../composables/useAdminList'
import {
  fetchAdminProviders,
  toggleProvider,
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

async function onToggle(provider: AdminAiProvider) {
  try {
    await toggleProvider(provider.code)
    show('info', provider.enabled ? '已禁用' : '已启用')
    void search()
  } catch (err) {
    show('warn', err instanceof Error ? err.message : '操作失败')
  }
}
</script>
