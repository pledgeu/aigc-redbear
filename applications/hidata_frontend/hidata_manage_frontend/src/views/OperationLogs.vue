<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">系统</p>
        <h1>操作记录</h1>
        <p class="page-description">追踪管理员操作、资源变更与审计时间线</p>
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
          placeholder="搜索操作人、动作或内容"
          @keyup.enter="search"
        />
      </label>
    </div>

    <div class="admin-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead>
          <tr>
            <th>ID</th>
            <th>操作人</th>
            <th>动作</th>
            <th>详情</th>
            <th>时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="op in rows" :key="op.id">
            <td>#{{ op.id }}</td>
            <td class="cell">{{ op.account }}</td>
            <td><code>{{ op.action }}</code></td>
            <td class="cell">{{ op.detail || '—' }}</td>
            <td class="cell">{{ op.created_at }}</td>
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
  </section>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Refresh, Search } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminList } from '../composables/useAdminList'
import { fetchAdminOperations } from '../api/admin'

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
} = useAdminList((params) => fetchAdminOperations(params))

const pageMetrics = computed(() => [
  { label: '审计记录', value: total.value.toLocaleString(), hint: '当前筛选结果', tone: 'blue' as const },
  { label: '本页操作人', value: new Set(rows.value.map((item) => item.account)).size, hint: '涉及管理员数量', tone: 'green' as const },
  { label: '本页动作类型', value: new Set(rows.value.map((item) => item.action)).size, hint: '不同操作事件', tone: 'amber' as const },
  { label: '最近记录', value: rows.value[0]?.created_at?.slice(5, 16) || '—', hint: '最新审计时间', tone: 'blue' as const },
])
</script>
