<template>
  <section>
    <header class="page-header">
      <div>
        <p class="eyebrow">内容管理</p>
        <h1>{{ typeLabel }}</h1>
        <p class="page-description">查看生成内容、媒体状态与积分消耗</p>
      </div>
      <button class="refresh-btn" :disabled="loading" @click="search">
        <Refresh :class="{ spinning: loading }" />
        <span>刷新</span>
      </button>
    </header>

    <AdminMetricStrip :items="pageMetrics" />

    <div class="admin-toolbar">
      <div class="status-tabs" aria-label="内容类型筛选">
        <button
          v-for="t in contentTypes"
          :key="t.value"
          :class="{ active: type === t.value }"
          @click="goto(t.value)"
        >
          {{ t.label }}
        </button>
      </div>
      <label class="search-box search-box--split">
        <Search />
        <input
          v-model.trim="keyword"
          type="search"
          placeholder="搜索用户、任务或模型"
          @keyup.enter="search"
        />
      </label>
    </div>

    <p class="content-note">仅展示图片、视频、音频和文本生成记录；画布创建与保存记录不计入内容。</p>

    <div class="admin-panel">
      <table v-if="rows.length && !notFound" class="admin-table" :aria-busy="loading">
        <thead>
          <tr>
            <th style="width: 112px">预览</th>
            <th>ID</th>
            <th>用户</th>
            <th>任务类型</th>
            <th>模型</th>
            <th>状态</th>
            <th>积分</th>
            <th>提交时间</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in rows" :key="item.id">
            <td>
              <a
                v-if="item.preview_thumbnail_url && !previewFailedIds.has(item.id)"
                class="content-thumb-link"
                :href="item.preview_url || item.preview_thumbnail_url"
                target="_blank"
                rel="noopener noreferrer"
                :aria-label="`打开任务 #${item.id} 的${item.preview_type === 'video' ? '视频' : '图片'}`"
              >
                <img
                  class="content-thumb"
                  :src="item.preview_thumbnail_url"
                  :alt="`${item.task_type} 缩略图`"
                  width="96"
                  height="64"
                  loading="lazy"
                  decoding="async"
                  @error="markPreviewFailed(item.id)"
                />
                <span v-if="item.preview_type === 'video'" class="content-thumb-play" aria-hidden="true">▶</span>
              </a>
              <span v-else class="content-thumb content-thumb--empty">
                {{ item.status === 'failed' ? '失败' : item.preview_type === 'video' ? '🎬' : '🖼' }}
              </span>
            </td>
            <td>#{{ item.id }}</td>
            <td class="cell">{{ item.account }}</td>
            <td class="cell">{{ item.task_type }}</td>
            <td class="cell">{{ crbDisplayText(item.model) || '未记录' }}</td>
            <td>
              <span class="badge" :class="statusBadge(item.status)">{{ statusLabel(item.status) }}</span>
            </td>
            <td>{{ item.cost_point || 0 }}</td>
            <td class="cell">{{ item.submitted_time || '—' }}</td>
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

  </section>
</template>

<script setup lang="ts">
import { crbDisplayText, crbSearchTerm } from '@hidata/frontend-sdk/model-display'
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Refresh, Search } from '@element-plus/icons-vue'
import AdminState from '../components/AdminState.vue'
import AdminMetricStrip from '../components/AdminMetricStrip.vue'
import { useAdminList } from '../composables/useAdminList'
import {
  fetchContentOfType,
  type ContentType,
} from '../api/admin'

const route = useRoute()
const router = useRouter()
const previewFailedIds = ref(new Set<number>())

function markPreviewFailed(id: number) {
  previewFailedIds.value = new Set(previewFailedIds.value).add(id)
}

const contentTypes: Array<{ label: string; value: ContentType }> = [
  { label: '图片', value: 'image' },
  { label: '视频', value: 'video' },
  { label: '音频', value: 'audio' },
  { label: '文本', value: 'text' },
]

function resolveContentType(raw: unknown): ContentType {
  const known = contentTypes.some((t) => t.value === raw)
  return known ? (raw as ContentType) : 'image'
}

const type = ref<ContentType>(resolveContentType(route.params.type))

const typeLabel = computed(
  () => contentTypes.find((t) => t.value === type.value)?.label ?? '内容管理',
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
} = useAdminList((params) => fetchContentOfType(type.value, { ...params, keyword: crbSearchTerm(params.keyword) }))

const pageMetrics = computed(() => [
  { label: `${typeLabel.value}内容`, value: total.value.toLocaleString(), hint: '当前分类任务总数', tone: 'blue' as const },
  { label: '生成成功', value: rows.value.filter((item) => item.status === 'success').length, hint: '本页可审核内容', tone: 'green' as const },
  { label: '处理中', value: rows.value.filter((item) => item.status === 'running').length, hint: '本页执行中任务', tone: 'amber' as const },
  { label: '积分消耗', value: rows.value.reduce((sum, item) => sum + Number(item.cost_point || 0), 0).toLocaleString(), hint: '本页任务消耗', tone: 'blue' as const },
])

// 只处理内容页自身的参数变化。组件被 KeepAlive 缓存后，切换到其他
// 管理页面不会再误触发内容请求；返回相同分类时直接显示缓存结果。
watch(
  () => route.params.type,
  (raw) => {
    if (route.name !== 'content') return
    if (
      typeof raw === 'string' &&
      !contentTypes.some((t) => t.value === raw)
    ) {
      void router.replace({ name: 'content', params: { type: 'image' } })
      return
    }
    const nextType = resolveContentType(raw)
    if (nextType === type.value) return
    type.value = nextType
    page.value = 1
    search()
  },
  { immediate: true },
)

function goto(value: ContentType) {
  if (value === type.value) return
  void router.push({ name: 'content', params: { type: value } })
}
</script>
