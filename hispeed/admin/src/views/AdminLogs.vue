<template>
  <section class="admin-logs-view">
      <header class="page-header">
        <div>
          <p class="eyebrow">ADMIN · GENERATION AUDIT</p>
          <h1>用户生成任务</h1>
          <p class="page-description">查看每一条用户任务、执行阶段和完整处理日志</p>
        </div>
        <button class="refresh-btn" :disabled="loading" @click="refreshAll">
          <Refresh :class="{ spinning: loading }" />
          <span>刷新</span>
        </button>
      </header>

      <section class="toolbar">
        <div class="search-box">
          <Search />
          <input v-model.trim="keyword" type="search" placeholder="任务 ID / 任务号 / 用户 / 模型 / 错误码 / 提示词" @keyup.enter="applyFilters" />
          <button v-if="keyword" class="search-clear" type="button" aria-label="清空搜索" @click="clearKeyword">×</button>
          <button class="search-submit" type="button" @click="applyFilters">查询</button>
        </div>
        <label class="user-filter">
          <User />
          <select v-model="selectedUserId" aria-label="按用户筛选" @change="applyUserFilter">
            <option value="">全部用户</option>
            <option v-for="user in users" :key="user.user_id" :value="String(user.user_id)">
              {{ userOptionLabel(user) }} · {{ user.task_count }} 条
            </option>
          </select>
        </label>
        <div class="status-tabs" aria-label="状态筛选">
          <button v-for="item in statusOptions" :key="item.value" :class="{ active: status === item.value }" @click="setStatus(item.value)">
            {{ item.label }}
          </button>
        </div>
      </section>

      <section class="summary-row">
        <div class="summary-item success">
          <span>成功</span>
          <strong>{{ responseSummary.success }}</strong>
        </div>
        <div class="summary-item running">
          <span>进行中</span>
          <strong>{{ responseSummary.running }}</strong>
        </div>
        <div class="summary-item failed">
          <span>失败</span>
          <strong>{{ responseSummary.failed }}</strong>
        </div>
        <div class="summary-item">
          <span>积分消耗</span>
          <strong>{{ responseSummary.cost_point }}</strong>
        </div>
      </section>

      <section class="content-grid">
        <div class="group-list">
          <div v-if="errorMessage" class="state-message failed">{{ errorMessage }}</div>
          <div v-else-if="loading && !showResultsWhileRefreshing" class="state-message is-loading">
            <strong>正在加载任务日志…</strong>
            <small>首次连接会同步汇总与任务信息，请稍候，无需重复刷新</small>
          </div>
          <div v-else-if="items.length === 0" class="state-message">暂无日志</div>

          <template v-else>
            <div class="task-list-header">
              <span>共 {{ total }} 条任务</span>
              <span>按提交时间倒序 · 上海 UTC+8</span>
            </div>
            <div class="task-audit-table">
              <div class="task-audit-row task-audit-head" aria-hidden="true">
                <span>提交时间</span>
                <span>任务</span>
                <span>用户</span>
                <span>模型</span>
                <span>状态 / 阶段</span>
                <span>耗时</span>
                <span>积分</span>
                <span>操作</span>
              </div>
              <button
                v-for="task in items"
                :key="task.id"
                class="task-audit-row"
                :class="{ selected: selected?.id === task.id }"
                @click="openDetail(task)"
              >
                <span class="task-audit-time">
                  <b>{{ datePart(task.submitted_time) }}</b>
                  <small>{{ timePart(task.submitted_time) }}</small>
                </span>
                <span class="task-audit-task">
                  <b>#{{ task.id }} · {{ task.task_type }}</b>
                  <small :title="task.task_id || task.task_no">{{ task.task_id || task.task_no || '无任务号' }}</small>
                </span>
                <span class="task-audit-user">
                  <i>{{ userInitial(task) }}</i>
                  <span>
                    <b>{{ task.username || task.account }}</b>
                    <small>{{ task.account }}</small>
                  </span>
                </span>
                <span class="task-audit-task">
                  <span class="task-audit-model" :title="task.display_model || task.model">{{ task.display_model || task.model || '未记录' }}</span>
                  <small v-if="task.provider">{{ task.provider }}</small>
                </span>
                <span class="task-audit-state">
                  <em class="task-row-status" :class="task.status">{{ statusLabel(task.status) }}</em>
                  <small>{{ executionStageText(task) }}<template v-if="task.attempt_count"> · 第 {{ task.attempt_count }} 次</template></small>
                  <span v-if="task.status === 'running'" class="progress-track"><i :style="{ width: `${task.progress || 0}%` }" /></span>
                  <small v-if="task.error_code" class="task-error-code">{{ task.error_code }}</small>
                </span>
                <span class="task-audit-duration">{{ durationText(task.total_duration_seconds) }}</span>
                <span class="task-audit-cost">{{ task.cost_point }}</span>
                <span class="task-audit-action">
                  查看日志 <ArrowRight />
                </span>
              </button>
            </div>
            <div class="pagination-bar">
              <button :disabled="page <= 1 || loading" @click="changePage(page - 1)">上一页</button>
              <span>第 {{ page }} / {{ totalPages }} 页</span>
              <button :disabled="page >= totalPages || loading" @click="changePage(page + 1)">下一页</button>
            </div>
          </template>
        </div>

      </section>
    <Teleport to="body">
      <div v-if="selected" class="detail-modal-backdrop" role="presentation" @click.self="closeDetail">
        <article class="detail-panel detail-modal" :class="selected.status" role="dialog" aria-modal="true" aria-label="任务详情">
          <div class="detail-head">
            <div>
              <p class="eyebrow">任务 #{{ selected.id }} · {{ selected.task_id || selected.task_no || '无任务号' }}</p>
              <h2>{{ selected.task_type }}</h2>
            </div>
            <div class="detail-actions">
              <span class="status-pill" :class="selected.status">
                {{ statusLabel(selected.status) }}
              </span>
              <button class="detail-close" type="button" aria-label="关闭任务详情" @click="closeDetail">×</button>
            </div>
          </div>

          <div v-if="detailLoading" class="state-message is-loading detail-loading">
            <strong>正在加载任务详情…</strong>
            <small>列表只传输必要字段，完整信息在打开时按需读取</small>
          </div>
          <div v-else-if="detailError" class="state-message failed detail-loading">
            {{ detailError }}
          </div>

          <template v-else>
          <section class="execution-log-section">
            <div class="section-title-row">
              <div>
                <h3>执行日志</h3>
                <small>按时间记录任务从提交、排队到供应商处理及结果落库的完整链路</small>
              </div>
              <span>{{ selected.execution_logs?.length || 0 }} 条</span>
            </div>
            <ol v-if="selected.execution_logs?.length" class="execution-timeline">
              <li v-for="(entry, index) in selected.execution_logs" :key="`${entry.time}-${index}`" :class="entry.level">
                <i aria-hidden="true" />
                <div class="execution-log-head">
                  <span class="execution-stage">{{ logStageText(entry.stage) }}</span>
                  <time>{{ entry.time || '时间未记录' }}</time>
                </div>
                <strong>{{ entry.message }}</strong>
                <details v-if="entry.detail">
                  <summary>查看本步骤数据</summary>
                  <pre>{{ formatJson(entry.detail) }}</pre>
                </details>
              </li>
            </ol>
            <div v-else class="detail-media-empty compact">当前任务没有可用的执行日志</div>
          </section>

          <section v-if="selected.status === 'success'" class="detail-media-block">
            <div class="detail-media-head">
              <div>
                <h3>生成结果缩略图</h3>
                <small>后台不自动加载原图或视频，避免占用带宽</small>
              </div>
              <a
                v-if="selected.preview_url"
                :href="selected.preview_url"
                target="_blank"
                rel="noopener noreferrer"
              >打开原始文件</a>
            </div>
            <div v-if="selected.preview_thumbnail_url && !detailPreviewFailed" class="detail-media" :class="selected.preview_type">
              <img
                class="detail-media__thumbnail"
                :src="selected.preview_thumbnail_url"
                :alt="`${selected.task_type} 低画质缩略图`"
                decoding="async"
                fetchpriority="low"
                @error="markBrokenDetailPreview"
              />
              <span v-if="selected.preview_type === 'video'" class="detail-media__video-label">
                <VideoPlay /> 视频封面
              </span>
            </div>
            <div v-else class="detail-media-empty">
              <Picture v-if="selected.preview_type === 'image'" />
              <VideoCamera v-else />
              <span>{{ detailPreviewFailed ? '媒体预览加载失败，可尝试打开原始文件' : '该任务未记录可预览的媒体地址' }}</span>
            </div>
          </section>

          <dl class="detail-lines">
            <div><dt>用户</dt><dd>{{ selected.username }}（{{ selected.account }}）</dd></div>
            <div><dt>任务 ID</dt><dd>{{ selected.id }}</dd></div>
            <div><dt>任务号</dt><dd>{{ selected.task_id || selected.task_no || '未记录' }}</dd></div>
            <div><dt>任务类型</dt><dd>{{ selected.task_type }}</dd></div>
            <div><dt>使用模型</dt><dd>{{ selected.display_model || selected.model || '未记录' }}</dd></div>
            <div><dt>供应商</dt><dd>{{ selected.provider || '未记录' }}</dd></div>
            <div><dt>进度</dt><dd>{{ selected.progress ?? 0 }}%</dd></div>
            <div><dt>输出文件</dt><dd>{{ selected.output_count ?? 0 }} 个</dd></div>
            <div><dt>积分消耗</dt><dd>{{ selected.cost_point }}</dd></div>
            <div class="token-usage-line">
              <dt>Token 消耗</dt>
              <dd :class="{ muted: !selected.token_usage?.reported }">{{ tokenUsageText(selected) }}</dd>
            </div>
            <div v-if="selected.token_usage?.reported">
              <dt>Token 明细</dt>
              <dd>{{ tokenUsageBreakdown(selected.token_usage) }}</dd>
            </div>
            <div v-if="selected.status === 'failed'"><dt>积分处理</dt><dd>{{ billingStatusText(selected) }}</dd></div>
            <div v-if="selected.status === 'failed'"><dt>错误类型</dt><dd>{{ selected.error_code || '未分类' }}</dd></div>
            <div v-if="selected.provider_error_code"><dt>供应商错误码</dt><dd>{{ selected.provider_error_code }}</dd></div>
            <div v-if="selected.provider_http_status"><dt>供应商 HTTP 状态</dt><dd>{{ selected.provider_http_status }}</dd></div>
            <div v-if="selected.provider_task_id"><dt>供应商任务 ID</dt><dd>{{ selected.provider_task_id }}</dd></div>
            <div v-if="selected.aiend_error_code"><dt>AI 端错误码</dt><dd>{{ selected.aiend_error_code }}</dd></div>
            <div><dt>提交时间（上海 UTC+8）</dt><dd>{{ selected.submitted_time || '未记录' }}</dd></div>
            <div><dt>Worker 开始时间</dt><dd>{{ selected.started_time || '尚未开始' }}</dd></div>
            <div v-if="selected.provider_succeeded_time"><dt>供应商完成时间</dt><dd>{{ selected.provider_succeeded_time }}</dd></div>
            <div><dt>完成时间（上海 UTC+8）</dt><dd>{{ selected.finished_time || '未完成' }}</dd></div>
            <div><dt>队列等待</dt><dd>{{ durationText(selected.queue_duration_seconds) }}</dd></div>
            <div><dt>供应商处理</dt><dd>{{ durationText(selected.provider_duration_seconds) }}</dd></div>
            <div><dt>结果转存</dt><dd>{{ durationText(selected.persistence_duration_seconds) }}</dd></div>
            <div><dt>总耗时</dt><dd>{{ durationText(selected.total_duration_seconds) }}</dd></div>
            <div><dt>执行阶段 / 尝试</dt><dd>{{ executionStageText(selected) }} / {{ selected.attempt_count }}</dd></div>
            <div><dt>原始状态</dt><dd>{{ selected.raw_status || '未记录' }}</dd></div>
          </dl>

          <section v-if="selected.media_parameters?.length" class="detail-block generation-parameters">
            <div class="parameter-title-row">
              <div>
                <h3>图片 / 视频生成参数</h3>
                <p>展示本次实际提交任务中可审计的媒体参数</p>
              </div>
              <span>{{ selected.media_parameters.length }} 项</span>
            </div>
            <div class="generation-parameter-grid">
              <article v-for="item in selected.media_parameters" :key="item.key">
                <span>{{ item.label }}</span>
                <strong>{{ item.value }}</strong>
              </article>
            </div>
          </section>

          <div v-if="selected.prompt" class="detail-block">
            <h3>提示词</h3>
            <p>{{ selected.prompt }}</p>
          </div>

          <div v-if="selected.negative_prompt" class="detail-block">
            <h3>负向提示词</h3>
            <p>{{ selected.negative_prompt }}</p>
          </div>

          <div class="detail-block diagnostic-block">
            <h3>请求与供应商快照</h3>
            <p class="diagnostic-note">签名参数、令牌和内嵌媒体数据会自动隐藏。</p>
            <details open>
              <summary>生成请求参数</summary>
              <pre>{{ formatJson(selected.request_payload || {}) }}</pre>
            </details>
            <details v-if="hasContent(selected.usage_metrics)">
              <summary>供应商用量数据</summary>
              <pre>{{ formatJson(selected.usage_metrics) }}</pre>
            </details>
            <details v-if="hasContent(selected.platform_timings)">
              <summary>平台链路耗时</summary>
              <pre>{{ formatJson(selected.platform_timings) }}</pre>
            </details>
            <details v-if="hasContent(selected.provider_snapshot)">
              <summary>供应商处理快照</summary>
              <pre>{{ formatJson(selected.provider_snapshot) }}</pre>
            </details>
            <details v-if="selected.outputs?.length">
              <summary>输出文件记录（{{ selected.outputs.length }}）</summary>
              <pre>{{ formatJson(selected.outputs) }}</pre>
            </details>
          </div>

          <div v-if="selected.status === 'failed'" class="detail-block error-block">
            <h3>失败根因</h3>
            <p>{{ selected.root_error || '当前记录没有错误详情' }}</p>
            <p v-if="selected.failure_guidance">{{ selected.failure_guidance }}</p>
            <div v-if="selected.raw_error && selected.raw_error !== selected.root_error" class="provider-raw-error">
              <h3>{{ hasProviderError(selected) ? '供应商原始输出' : '平台原始错误' }}</h3>
              <pre>{{ selected.raw_error }}</pre>
            </div>
          </div>
          </template>
        </article>
      </div>
    </Teleport>
  </section>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowRight, Picture, Refresh, Search, User, VideoCamera, VideoPlay } from '@element-plus/icons-vue'
import { adminFetch } from '../services/adminAuth'
import { unwrap } from '../api/admin'

const emit = defineEmits<{
  accessDenied: []
}>()

type LogStatus = 'success' | 'running' | 'failed'
type FilterStatus = 'all' | LogStatus

interface TaskLog {
  id: number
  task_id?: string
  task_no?: string
  user_id: number
  account: string
  username: string
  task_type: string
  title?: string
  prompt?: string
  negative_prompt?: string
  model: string
  display_model?: string
  provider?: string
  progress?: number
  quoted_point?: number
  cost_point: number
  refunded_point?: number
  billing_status?: 'charged' | 'refunded' | 'not_charged'
  submitted_time: string
  started_time?: string
  provider_succeeded_time?: string
  finished_time?: string
  queue_duration_seconds?: number | null
  provider_duration_seconds?: number | null
  persistence_duration_seconds?: number | null
  total_duration_seconds?: number | null
  execution_stage?: string
  attempt_count?: number
  max_attempts?: number
  raw_status?: string
  status: LogStatus
  root_error?: string
  error_code?: string
  provider_error_code?: string
  provider_http_status?: number | null
  provider_task_id?: string
  aiend_error_code?: string
  failure_category?: string
  failure_guidance?: string
  raw_error?: string
  preview_url?: string
  preview_thumbnail_url?: string
  preview_type?: 'image' | 'video'
  output_count?: number
  outputs?: Array<Record<string, unknown>>
  token_usage?: TokenUsage
  usage_metrics?: Record<string, unknown>
  media_parameters?: MediaParameter[]
  platform_timings?: Record<string, unknown>
  request_payload?: Record<string, unknown>
  provider_snapshot?: Record<string, unknown>
  execution_logs?: ExecutionLog[]
}

interface TokenUsage {
  reported: boolean
  input_tokens?: number | null
  output_tokens?: number | null
  cached_tokens?: number | null
  reasoning_tokens?: number | null
  total_tokens?: number | null
}

interface MediaParameter {
  key: string
  label: string
  value: string | number
}

interface ExecutionLog {
  time: string
  stage: string
  level: 'info' | 'success' | 'error'
  message: string
  detail?: unknown
}

const hasProviderError = (task: TaskLog) => Boolean(
  task.provider_error_code || task.provider_http_status || task.aiend_error_code,
)

const executionStageText = (task: TaskLog) => {
  if (task.execution_stage === 'provider_succeeded' && task.status === 'failed') {
    return '供应商已成功，平台后处理失败'
  }
  const labels: Record<string, string> = {
    provider_pending: '等待提交供应商',
    provider_submitted: '供应商处理中',
    provider_succeeded: '供应商已成功，平台后处理中',
    completed: '平台处理完成',
  }
  return labels[task.execution_stage || ''] || task.execution_stage || '未记录'
}

interface UserOption {
  user_id: number
  account: string
  username: string
  task_count: number
}

function userOptionLabel(user: UserOption) {
  const username = user.username?.trim()
  const account = user.account?.trim()
  return username && account && username !== account
    ? `${username}（${account}）`
    : username || account || `用户 #${user.user_id}`
}

interface LogResponse {
  items: TaskLog[]
  total: number
}

interface SummaryResponse {
  success: number
  running: number
  failed: number
  cost_point: number
}

const items = ref<TaskLog[]>([])
const users = ref<UserOption[]>([])
const selected = ref<TaskLog | null>(null)
const detailPreviewFailed = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
let detailRequestVersion = 0
const loading = ref(false)
const showResultsWhileRefreshing = ref(false)
const errorMessage = ref('')
const keyword = ref('')
const selectedUserId = ref('')
const status = ref<FilterStatus>('all')
const page = ref(1)
const pageSize = 30
const total = ref(0)
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const responseSummary = ref<SummaryResponse>({ success: 0, running: 0, failed: 0, cost_point: 0 })
const ADMIN_LOG_CACHE_KEY = 'hidata.admin.logs.cache.v1'

function adminLogCacheKey() {
  try {
    const userId = Number(JSON.parse(localStorage.getItem('user') || '{}')?.id || 0)
    return userId > 0 ? `${ADMIN_LOG_CACHE_KEY}.${userId}` : ''
  } catch {
    return ''
  }
}

const statusOptions: Array<{ label: string; value: FilterStatus }> = [
  { label: '全部', value: 'all' },
  { label: '成功', value: 'success' },
  { label: '进行中', value: 'running' },
  { label: '失败', value: 'failed' },
]

async function fetchLogs() {
  showResultsWhileRefreshing.value = items.value.length > 0
  loading.value = true
  errorMessage.value = ''
  try {
    const params = new URLSearchParams({
      status: status.value,
      keyword: keyword.value,
      limit: String(pageSize),
      offset: String((page.value - 1) * pageSize),
    })
    if (selectedUserId.value) params.set('user_id', selectedUserId.value)
    const response = await adminFetch(`/api/admin/logs/tasks?${params.toString()}`)
    const data = await unwrap<LogResponse>(response, '日志加载失败')
    items.value = data.items || []
    total.value = data.total || 0
    persistCachedLogs()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '日志加载失败'
  } finally {
    loading.value = false
    showResultsWhileRefreshing.value = false
  }
}

async function fetchUsers() {
  try {
    const response = await adminFetch('/api/admin/logs/users')
    users.value = await unwrap<UserOption[]>(response, '用户筛选加载失败')
    persistCachedLogs()
  } catch {
    // User options are supplementary; cached values keep the page usable.
  }
}

async function fetchSummary() {
  try {
    const params = new URLSearchParams({ keyword: keyword.value })
    if (selectedUserId.value) params.set('user_id', selectedUserId.value)
    const response = await adminFetch(`/api/admin/logs/summary?${params.toString()}`)
    responseSummary.value = await unwrap<SummaryResponse>(response, '任务汇总加载失败')
    persistCachedLogs()
  } catch {
    // Summary failure must not block cards or media auditing.
  }
}

function persistCachedLogs() {
  try {
    const cacheKey = adminLogCacheKey()
    if (!cacheKey) return
    sessionStorage.setItem(cacheKey, JSON.stringify({
      cachedAt: Date.now(),
      items: items.value.map(item => ({ ...item, provider: undefined })),
      users: users.value,
      total: total.value,
      summary: responseSummary.value,
    }))
  } catch {
    // A cache write must never block live admin data.
  }
}

function refreshAll() {
  void Promise.all([fetchLogs(), fetchUsers(), fetchSummary()])
}

function restoreCachedLogs() {
  try {
    const cacheKey = adminLogCacheKey()
    if (!cacheKey) return
    const cached = JSON.parse(sessionStorage.getItem(cacheKey) || '{}')
    if (
      !Number.isFinite(Number(cached.cachedAt))
      || Date.now() - Number(cached.cachedAt) > 5 * 60 * 1000
      || !Array.isArray(cached.items)
    ) return
    items.value = cached.items
    users.value = Array.isArray(cached.users) ? cached.users : []
    total.value = Number(cached.total || cached.items.length)
    responseSummary.value = cached.summary || responseSummary.value
  } catch {
    // Ignore malformed tab-local cache and continue with the live request.
  }
}

function applyFilters() {
  closeDetail()
  items.value = []
  page.value = 1
  void Promise.all([fetchLogs(), fetchSummary()])
}

function clearKeyword() {
  keyword.value = ''
  applyFilters()
}

function applyUserFilter() {
  closeDetail()
  items.value = []
  page.value = 1
  void Promise.all([fetchLogs(), fetchSummary()])
}

function setStatus(nextStatus: FilterStatus) {
  closeDetail()
  items.value = []
  status.value = nextStatus
  page.value = 1
  void fetchLogs()
}

function changePage(nextPage: number) {
  if (nextPage < 1 || nextPage > totalPages.value || nextPage === page.value) return
  closeDetail()
  items.value = []
  page.value = nextPage
  void fetchLogs()
}

function closeDetail() {
  detailRequestVersion += 1
  selected.value = null
  detailPreviewFailed.value = false
  detailLoading.value = false
  detailError.value = ''
}

async function openDetail(task: TaskLog) {
  const requestVersion = ++detailRequestVersion
  detailPreviewFailed.value = false
  detailError.value = ''
  detailLoading.value = true
  selected.value = task
  try {
    const response = await adminFetch(`/api/admin/logs/tasks/${task.id}`)
    const detail = await unwrap<TaskLog>(response, '任务详情加载失败')
    if (requestVersion !== detailRequestVersion) return
    selected.value = detail
  } catch (error) {
    if (requestVersion !== detailRequestVersion) return
    detailError.value = error instanceof Error ? error.message : '任务详情加载失败'
  } finally {
    if (requestVersion === detailRequestVersion) detailLoading.value = false
  }
}

function statusLabel(taskStatus: LogStatus) {
  if (taskStatus === 'success') return '成功'
  if (taskStatus === 'running') return '进行中'
  return '失败'
}

function durationText(value: number | null | undefined) {
  if (value === null || value === undefined || !Number.isFinite(value)) return '尚未记录'
  if (value < 60) return `${value.toFixed(value < 10 ? 1 : 0)} 秒`
  const minutes = Math.floor(value / 60)
  const seconds = Math.round(value % 60)
  return `${minutes} 分 ${seconds} 秒`
}

function billingStatusText(task: TaskLog) {
  if (task.billing_status === 'refunded') {
    return `已自动退还 ${task.refunded_point || 0} 积分`
  }
  if (task.billing_status === 'not_charged') return '未扣除积分'
  return `已结算 ${task.cost_point} 积分`
}

function formatTokenCount(value: number | null | undefined) {
  return typeof value === 'number' && Number.isFinite(value)
    ? value.toLocaleString('zh-CN')
    : '—'
}

function tokenUsageText(task: TaskLog) {
  if (!task.token_usage?.reported) return '供应商未返回 Token 用量'
  return `${formatTokenCount(task.token_usage.total_tokens)} Token`
}

function tokenUsageBreakdown(usage: TokenUsage) {
  const parts = [
    usage.input_tokens !== null && usage.input_tokens !== undefined
      ? `输入 ${formatTokenCount(usage.input_tokens)}`
      : '',
    usage.output_tokens !== null && usage.output_tokens !== undefined
      ? `输出 ${formatTokenCount(usage.output_tokens)}`
      : '',
    usage.cached_tokens !== null && usage.cached_tokens !== undefined
      ? `缓存 ${formatTokenCount(usage.cached_tokens)}`
      : '',
    usage.reasoning_tokens !== null && usage.reasoning_tokens !== undefined
      ? `推理 ${formatTokenCount(usage.reasoning_tokens)}`
      : '',
  ].filter(Boolean)
  return parts.join(' · ') || '仅返回总 Token'
}

function userInitial(task: TaskLog) {
  return (task.username || task.account || 'U').slice(0, 1).toUpperCase()
}

function datePart(value: string) {
  return value?.split(' ')[0] || '—'
}

function timePart(value: string) {
  return value?.split(' ')[1] || ''
}

function logStageText(stage: string) {
  const labels: Record<string, string> = {
    submitted: '任务提交',
    queue: '队列调度',
    provider_poll: '供应商轮询',
    worker: 'Worker 执行',
    provider: '供应商任务',
    provider_succeeded: '供应商完成',
    persistence: '结果转存',
    completed: '任务完成',
    failed: '任务失败',
  }
  return labels[stage] || stage || '未知阶段'
}

function formatJson(value: unknown) {
  return JSON.stringify(value, null, 2)
}

function hasContent(value: unknown) {
  return Boolean(value && typeof value === 'object' && Object.keys(value).length)
}

function markBrokenDetailPreview() {
  detailPreviewFailed.value = true
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') closeDetail()
}

onMounted(() => {
  window.addEventListener('keydown', handleKeydown)
  restoreCachedLogs()
  refreshAll()
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
})
</script>
