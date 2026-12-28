<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">AI 服务</p>
        <h1>调用记录</h1>
        <p class="page-description">追踪模型调用、任务状态与积分结算</p>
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
        <input
          v-model.trim="keyword"
          type="search"
          placeholder="搜索任务号、用户或模型"
          @keyup.enter="search"
        />
      </label>
      <div class="status-tabs" aria-label="调用状态筛选">
        <button v-for="item in statusOptions" :key="item.value" type="button" :class="{ active: status === item.value }" @click="setStatus(item.value)">
          {{ item.label }}
        </button>
      </div>
    </div>

    <div class="admin-panel calls-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead>
          <tr>
            <th>任务号</th>
            <th>用户</th>
            <th>模型 / 实际供应商</th>
            <th>任务类型</th>
            <th>状态</th>
            <th>积分</th>
            <th>提交时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="call in rows" :key="call.id">
            <td><code class="task-id">{{ call.task_id || '#' + call.id }}</code></td>
            <td class="cell">{{ call.account }}</td>
            <td class="cell">
              {{ call.model_code || '未记录' }}
              <strong v-if="call.provider" class="call-provider">{{ call.provider }}</strong>
            </td>
            <td>{{ call.task_type }}</td>
            <td>
              <span class="badge" :class="statusBadge(call.status)">{{ statusLabel(call.status) }}</span>
            </td>
            <td>{{ call.cost_point }}</td>
            <td class="cell">{{ call.submitted_time }}</td>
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
      <div v-if="toast" class="admin-toast" :class="toast.kind === 'warn' ? 'is-warn' : 'is-info'">
        <span>{{ toast.text }}</span>
      </div>
    </Transition>
  </section>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Refresh, Search } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminList, useAdminToast } from '../composables/useAdminList'
import { fetchAdminCalls } from '../api/admin'

const route = useRoute()
const status = ref(String(route.query.status || 'all'))
const statusOptions = [
  { label: '全部', value: 'all' },
  { label: '成功', value: 'success' },
  { label: '处理中', value: 'running' },
  { label: '失败', value: 'failed' },
]

const {
  rows,
  total,
  totalPages,
  page,
  keyword,
  loading,
  notFound,
  error,
  search,
  changePage,
} = useAdminList((params) => fetchAdminCalls(params, status.value))

keyword.value = String(route.query.keyword || '')
let handledRoute = route.fullPath

const { toast } = useAdminToast()

const pageMetrics = computed(() => [
  { label: '调用总数', value: total.value.toLocaleString(), hint: '当前筛选结果', tone: 'blue' as const },
  { label: '本页成功', value: rows.value.filter((call) => call.status === 'success').length, hint: '已完成调用', tone: 'green' as const },
  { label: '本页处理中', value: rows.value.filter((call) => call.status === 'running').length, hint: '等待或执行中', tone: 'amber' as const },
  { label: '本页积分消耗', value: rows.value.reduce((sum, call) => sum + Number(call.cost_point || 0), 0).toLocaleString(), hint: '模型调用成本', tone: 'blue' as const },
])

function setStatus(value: string) {
  status.value = value
  search()
}

watch(
  () => route.fullPath,
  (fullPath) => {
    if (route.name !== 'ai-calls' || fullPath === handledRoute) return
    handledRoute = fullPath
    keyword.value = String(route.query.keyword || '')
    status.value = String(route.query.status || 'all')
    search()
  },
)

function statusLabel(status: string) {
  if (status === 'success') return '成功'
  if (status === 'failed') return '失败'
  if (status === 'running') return '进行中'
  return status || '未知'
}

function statusBadge(status: string) {
  if (status === 'success') return 'badge--enabled'
  if (status === 'failed') return 'badge--disabled'
  return 'badge--pending'
}
</script>

<style scoped>
.calls-panel { overflow-x: auto; }
.task-id { display: block; max-width: 17ch; overflow-wrap: anywhere; user-select: all; }
.call-provider { display: block; margin-top: 4px; color: #64b5ff; }
</style>
