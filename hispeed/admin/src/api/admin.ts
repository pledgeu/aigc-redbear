import { hiModelName } from '@hidata/frontend-sdk/model-display'
import { adminFetch } from '../services/adminAuth'
import { notFoundError } from '../composables/useAdminList'

/**
 * 管理后台 API 层。
 *
 * 各功能页均对接 manage_backend（8002）真实接口；接口返回 404（未实现）时由
 * unwrap 抛出 notFoundError()，前端用 useAdminList 的 notFound 空态兜底展示。
 */

const ADMIN_PREFIX = '/api/admin'

// 允许 App 注入「无权访问」处理，跨模块共享，
// 使新页面与 AdminLogs 对 403 的行为一致。
let accessDeniedHandler: (() => void) | null = null

export function setAdminAccessHandlers(handlers: {
  onAccessDenied?: () => void
}): void {
  accessDeniedHandler = handlers.onAccessDenied ?? null
}

/** 统一解包 { success, data }；404 视为接口未实现，401/403 触发统一的会话处理 */
export async function unwrap<T>(response: Response, fallback: string): Promise<T> {
  if (response.status === 404) throw notFoundError()
  const payload = (await response.json().catch(() => ({}))) as {
    success?: boolean
    data?: T
    message?: string
  }
  if (response.status === 401) {
    // 交由 SDK 处理（刷新/跳登录），这里统一抛错由调用方空态兜底
    throw new Error(payload.message || '登录状态已失效')
  }
  if (response.status === 403) {
    accessDeniedHandler?.()
    throw new Error(payload.message || fallback)
  }
  if (response.status === 428) {
    // A stale backend must not send the browser back to the retired password page.
    throw new Error('管理后台认证配置尚未更新，请联系管理员。')
  }
  if (!response.ok || payload.success === false || payload.data === undefined) {
    if (payload.message) throw new Error(payload.message)
    throw new Error(fallback)
  }
  return payload.data
}

function listUrl(path: string): string {
  return `${ADMIN_PREFIX}${path}`
}

// ---------- 通用分页工具 ----------
export interface PageParams {
  page: number
  pageSize: number
  keyword: string
  signal?: AbortSignal
}

export interface Paged<T> {
  items: T[]
  total: number
}

export interface OperationalHealth {
  status: 'ok' | 'degraded'
  reasons: string[]
  generation: {
    pending_count: number
    oldest_pending_age_seconds: number | null
    processing_count: number
    stale_processing_count: number
    outbox_ready_count: number
    oldest_outbox_age_seconds: number | null
    dead_letter_count: number
    workers: Array<{ service?: string; instance: string; release: string; age_seconds: number }>
    workers_by_lane: Record<'interactive' | 'video', Array<{ service?: string; instance: string; release: string; age_seconds: number }>>
    pending_by_lane: Record<'interactive' | 'video', { count: number; oldest_age_seconds: number | null }>
    queue_wait_24h: Record<'interactive' | 'video', {
      sample_count: number
      p50_seconds: number | null
      p95_seconds: number | null
      max_seconds: number | null
    }>
    stream_depths: Record<'interactive' | 'video' | 'legacy', number>
  }
  payments: {
    successful_without_credit_count: number
    oldest_uncredited_age_seconds: number | null
    recovery_workers: Array<{ instance: string; release: string; age_seconds: number }>
  }
}

export async function fetchOperationalHealth(): Promise<OperationalHealth> {
  const res = await adminFetch(`${ADMIN_PREFIX}/logs/health`)
  return unwrap<OperationalHealth>(res, '运行健康状态加载失败')
}

function queryString(params: PageParams, extra?: Record<string, string>): string {
  const sp = new URLSearchParams({
    offset: String((params.page - 1) * params.pageSize),
    limit: String(params.pageSize),
    keyword: params.keyword,
    ...extra,
  })
  return sp.toString()
}

// ---------- 用户管理 ----------
export interface AdminUser {
  registration_source?: 'company' | 'personal' | 'unrecorded'
  referral_company?: string
  referral_code?: string
  referral_recipient_user_id?: number | null
  referral_bound_at?: string
  id: number
  account: string
  username: string
  email?: string
  phone?: string
  role: string
  points_balance: number
  disabled: boolean
  created_at?: string
  last_login_at?: string
  last_login_ip?: string | null
}

export interface AdminUserDetail extends AdminUser {
  company?: string
  frozen_points: number
  total_recharged_points: number
  recharge_transaction_count: number
  total_consumed_points: number
  consumed_task_count: number
  recent_transactions: AdminPointTxn[]
}

export async function fetchAdminUsers(params: PageParams): Promise<Paged<AdminUser>> {
  const res = await adminFetch(`${listUrl('/users')}?${queryString(params)}`, { signal: params.signal })
  return unwrap<Paged<AdminUser>>(res, '用户列表加载失败')
}

export async function fetchAdminUserDetail(userId: number): Promise<AdminUserDetail> {
  const res = await adminFetch(`${listUrl(`/users/${userId}`)}`)
  return unwrap<AdminUserDetail>(res, '用户详情加载失败')
}

export interface AdminUserConsumptionItem {
  params?: Record<string, unknown>
  prompt?: string
  status?: string
  submitted_at?: string
  id: number
  user_id: number
  account: string
  username: string
  task_no: string
  title: string
  task_type: string
  model: string
  cost_point: number
  finished_at: string
}

export interface AdminUserConsumption extends Paged<AdminUserConsumptionItem> {
  report_mode?: 'usage'
  summary: { total_consumed_points: number }
}

export async function fetchAdminUserConsumption(
  userId: number | undefined,
  params: { startDate: string; endDate: string; page: number; pageSize: number; mode?: 'consumption' | 'usage'; signal?: AbortSignal },
): Promise<AdminUserConsumption> {
  const query = new URLSearchParams({
    start_date: params.startDate,
    end_date: params.endDate,
    offset: String((params.page - 1) * params.pageSize),
    limit: String(params.pageSize),
  })
  if (params.mode) query.set('mode', params.mode)
  const path = userId === undefined ? '/users/consumption' : `/users/${userId}/consumption`
  const res = await adminFetch(`${listUrl(path)}?${query}`, { signal: params.signal })
  return unwrap<AdminUserConsumption>(res, '积分消耗加载失败')
}

export async function exportAdminUserConsumption(
  userId: number | undefined,
  params: { startDate: string; endDate: string; mode?: 'consumption' | 'usage'; signal?: AbortSignal },
): Promise<Blob> {
  const query = new URLSearchParams({ start_date: params.startDate, end_date: params.endDate })
  if (params.mode) query.set('mode', params.mode)
  if (userId !== undefined) query.set('user_id', String(userId))
  const res = await adminFetch(`${listUrl('/users/consumption/export')}?${query}`, { signal: params.signal })
  if (!res.ok || !res.headers.get('content-type')?.includes('spreadsheetml.sheet')) {
    await unwrap<never>(res, '积分消耗导出失败')
    throw new Error('积分消耗导出失败，请重试')
  }
  return res.blob()
}

export async function toggleUser(userId: number): Promise<{ disabled: boolean }> {
  const res = await adminFetch(`${listUrl(`/users/${userId}/toggle`)}`, { method: 'PATCH' })
  return unwrap<{ disabled: boolean }>(res, '切换用户状态失败')
}

export async function resetUserPassword(userId: number, newPassword: string): Promise<{ id: number }> {
  const res = await adminFetch(`${listUrl(`/users/${userId}/password`)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ new_password: newPassword }),
  })
  return unwrap<{ id: number }>(res, '修改密码失败')
}

export interface InviteUserInput {
  account: string
  temporary_password: string
  username?: string
  email?: string
  role?: string
  initial_points?: number
}

export async function inviteUser(input: InviteUserInput): Promise<AdminUser> {
  const res = await adminFetch(`${listUrl('/users/invite')}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(input),
  })
  return unwrap<AdminUser>(res, '邀请用户失败')
}

// ---------- 内容管理 ----------
export type ContentType = 'image' | 'video' | 'audio' | 'text'

// 日志接口（已实现）单条记录结构
interface AdminLogItem {
  id: number
  user_id: number
  account: string
  username: string
  task_type: string
  model: string
  cost_point: number
  submitted_time: string
  status: string
  preview_url?: string
  preview_thumbnail_url?: string
  preview_type?: 'image' | 'video'
}

export interface AdminContent extends AdminLogItem {
  task_id: number
}

/**
 * 内容管理复用任务日志数据源，但把媒体分类和分页交给后端数据库完成。
 * 单次只返回当前页，避免旧实现固定拉取 200 条任务后再在浏览器中过滤。
 */
export async function fetchContentOfType(
  type: ContentType,
  params: PageParams,
): Promise<Paged<AdminContent>> {
  const query = new URLSearchParams({
    offset: String((params.page - 1) * params.pageSize),
    limit: String(params.pageSize),
    keyword: params.keyword,
    media_type: type,
  })
  const res = await adminFetch(
    `${listUrl('/logs/tasks')}?${query.toString()}`,
    { signal: params.signal },
  )
  const data = await unwrap<{ items: AdminLogItem[]; total: number }>(res, '内容列表加载失败')
  const items = (data.items || [])
    .map((item): AdminContent => ({ ...item, task_id: item.id }))
  return { items, total: data.total || 0 }
}

// ---------- AI 服务 ----------
// 管理端现提供模型/服务商的完整 CRUD 与启停接口（/api/admin/aimodels、/api/admin/aiproviders），
// 列表含禁用状态。调用记录仍复用日志接口 /api/admin/logs/tasks。

export interface AdminAiModel {
  id: number
  code: string
  provider_code: string
  name: string
  model_type: string
  input_types: string[]
  output_types: string[]
  typeLabel: string
  enabled: boolean
  is_hidden: boolean
  access_restricted: boolean
  allowed_user_ids: number[]
  allowed_users: Array<Pick<AdminUser, 'id' | 'account' | 'username'>>
  hidden_user_ids: number[]
  hidden_users: Array<Pick<AdminUser, 'id' | 'account' | 'username'>>
  default_params?: Record<string, unknown>
  pricing_config?: Record<string, unknown>
}

interface ManagedAiModel {
  id: number
  code: string
  name: string
  model_type: string
  provider_code?: string
  input_types?: string[]
  output_types?: string[]
  enabled: boolean
  is_hidden: boolean
  access_restricted?: boolean
  allowed_user_ids?: number[]
  allowed_users?: Array<Pick<AdminUser, 'id' | 'account' | 'username'>>
  hidden_user_ids?: number[]
  hidden_users?: Array<Pick<AdminUser, 'id' | 'account' | 'username'>>
  default_params?: Record<string, unknown>
  pricing_config?: Record<string, unknown>
}

function toAdminModel(m: ManagedAiModel): AdminAiModel {
  return {
    id: m.id,
    code: m.code,
    provider_code: m.provider_code || '—',
    name: hiModelName(m.name),
    model_type: m.model_type,
    input_types: m.input_types || [],
    output_types: m.output_types || [],
    typeLabel: [m.model_type, (m.output_types || []).join('/')].filter(Boolean).join(' · '),
    enabled: m.enabled,
    is_hidden: Boolean(m.is_hidden),
    access_restricted: Boolean(m.access_restricted),
    allowed_user_ids: m.allowed_user_ids || [],
    allowed_users: m.allowed_users || [],
    hidden_user_ids: m.hidden_user_ids || [],
    hidden_users: m.hidden_users || [],
    default_params: m.default_params,
    pricing_config: m.pricing_config,
  }
}

export async function fetchAdminModels(params: PageParams): Promise<Paged<AdminAiModel>> {
  const res = await adminFetch(`${listUrl('/aimodels')}?${queryString(params)}`)
  const data = await unwrap<{ items: ManagedAiModel[]; total: number }>(res, '模型列表加载失败')
  return { items: (data.items || []).map(toAdminModel), total: data.total || 0 }
}

export interface ModelInput {
  code: string
  name: string
  model_type: string
  provider_code?: string
  input_types?: string[]
  output_types?: string[]
  default_params?: Record<string, unknown>
  pricing_config?: Record<string, unknown>
}

export async function createModel(input: ModelInput): Promise<AdminAiModel> {
  return unwrap<ManagedAiModel>(
    await adminFetch(`${listUrl('/aimodels')}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
    '创建模型失败',
  ).then(toAdminModel)
}

export async function updateModel(code: string, input: ModelInput): Promise<AdminAiModel> {
  return unwrap<ManagedAiModel>(
    await adminFetch(`${listUrl(`/aimodels/${encodeURIComponent(code)}`)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
    '保存模型失败',
  ).then(toAdminModel)
}

export async function deleteModel(code: string): Promise<void> {
  await unwrap<Record<string, never>>(
    await adminFetch(`${listUrl(`/aimodels/${encodeURIComponent(code)}`)}`, { method: 'DELETE' }),
    '删除模型失败',
  )
}

export async function toggleModel(code: string): Promise<AdminAiModel> {
  return unwrap<ManagedAiModel>(
    await adminFetch(`${listUrl(`/aimodels/${encodeURIComponent(code)}/toggle`)}`, { method: 'PATCH' }),
    '切换模型状态失败',
  ).then(toAdminModel)
}

export async function setModelVisibility(code: string, isHidden: boolean): Promise<AdminAiModel> {
  return unwrap<ManagedAiModel>(
    await adminFetch(`${listUrl(`/aimodels/${encodeURIComponent(code)}/visibility`)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_hidden: isHidden }),
    }),
    '修改模型显示状态失败',
  ).then(toAdminModel)
}

export async function setModelAccess(code: string, allowedUserIds: number[], hiddenUserIds: number[] = []): Promise<AdminAiModel> {
  return unwrap<ManagedAiModel>(
    await adminFetch(`${listUrl(`/aimodels/${encodeURIComponent(code)}/access`)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ allowed_user_ids: allowedUserIds, hidden_user_ids: hiddenUserIds }),
    }),
    '修改模型可用用户失败',
  ).then(toAdminModel)
}

export interface ModelProviderRouteItem {
  provider_code: string
  provider_name: string
  model_code: string
  enabled: boolean
  priority: number | null
  provider_available: boolean
  model_available: boolean
  available: boolean
  model_codes?: string[]
  cooldown_seconds_by_mode?: Array<number | null>
}

export type RoutingStrategy = 'priority' | 'round_robin'

export interface SeedanceProviderRoute {
  family_code: string
  display_name: string
  primary_provider_code: string
  enabled_provider_codes: string[]
  routes: ModelProviderRouteItem[]
  strategy?: RoutingStrategy
  cooldown_seconds?: number
  supported_strategies?: RoutingStrategy[]
  supported_features?: Array<'priority_cooldown' | 'ordered_fallback'>
  /** False when the runtime is still using its safe registration-order default. */
  configured?: boolean
}

export async function fetchModelProviderRoute(family: string): Promise<SeedanceProviderRoute> {
  return unwrap<SeedanceProviderRoute>(
    await adminFetch(`${listUrl(`/model-provider-routes/${encodeURIComponent(family)}`)}`),
    '模型服务商策略加载失败',
  )
}

export async function fetchModelProviderRoutes(): Promise<SeedanceProviderRoute[]> {
  return unwrap<SeedanceProviderRoute[]>(await adminFetch(listUrl('/model-provider-routes')), '模型路由加载失败')
}

export async function saveModelProviderRoute(family: string, input: {
  enabled_provider_codes: string[]
  primary_provider_code: string
  strategy?: RoutingStrategy
  cooldown_seconds?: number
}): Promise<SeedanceProviderRoute> {
  return unwrap<SeedanceProviderRoute>(
    await adminFetch(`${listUrl(`/model-provider-routes/${encodeURIComponent(family)}`)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
    '模型服务商策略保存失败',
  )
}

export interface AdminAiProvider {
  id: number
  code: string
  name: string
  provider_type: string
  enabled: boolean
}

export async function fetchAdminProviders(params: PageParams): Promise<Paged<AdminAiProvider>> {
  const res = await adminFetch(`${listUrl('/aiproviders')}?${queryString(params)}`)
  const data = await unwrap<{ items: AdminAiProvider[]; total: number }>(res, '服务商列表加载失败')
  return { items: data.items || [], total: data.total || 0 }
}

export interface ProviderInput {
  code: string
  name: string
  provider_type?: string
}

export async function createProvider(input: ProviderInput): Promise<AdminAiProvider> {
  return unwrap<AdminAiProvider>(
    await adminFetch(`${listUrl('/aiproviders')}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
    '创建服务商失败',
  )
}

export async function updateProvider(code: string, input: ProviderInput): Promise<AdminAiProvider> {
  return unwrap<AdminAiProvider>(
    await adminFetch(`${listUrl(`/aiproviders/${encodeURIComponent(code)}`)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(input),
    }),
    '保存服务商失败',
  )
}

export async function deleteProvider(code: string): Promise<void> {
  await unwrap<Record<string, never>>(
    await adminFetch(`${listUrl(`/aiproviders/${encodeURIComponent(code)}`)}`, { method: 'DELETE' }),
    '删除服务商失败',
  )
}

export async function toggleProvider(code: string): Promise<AdminAiProvider> {
  return unwrap<AdminAiProvider>(
    await adminFetch(`${listUrl(`/aiproviders/${encodeURIComponent(code)}/toggle`)}`, { method: 'PATCH' }),
    '切换服务商状态失败',
  )
}

interface RawLogItem {
  id: number
  task_id?: string
  display_model?: string
  account: string
  task_type: string
  model: string
  cost_point: number
  submitted_time: string
  status: string
  provider?: string
  total_duration_seconds?: number | null
  preview_thumbnail_url?: string
  preview_type?: string
}

export interface AdminAiCall {
  id: number
  task_id?: string
  account: string
  model_code: string
  task_type: string
  status: string
  cost_point: number
  submitted_time: string
  provider?: string
  total_duration_seconds?: number | null
  preview_thumbnail_url?: string
}

export async function fetchAdminCalls(params: PageParams, status = ''): Promise<Paged<AdminAiCall>> {
  const qs = new URLSearchParams({
    offset: String((params.page - 1) * params.pageSize),
    limit: String(params.pageSize),
  })
  if (params.keyword) qs.set('keyword', params.keyword)
  if (status && status !== 'all') qs.set('status', status)
  qs.set('include_preview', 'false')
  const res = await adminFetch(`/api/admin/logs/tasks?${qs.toString()}`, {
    signal: params.signal,
  })
  const data = await unwrap<{ items: RawLogItem[]; total: number }>(res, '调用记录加载失败')
  const items = (data.items || []).map((log): AdminAiCall => ({
    id: log.id,
    task_id: log.task_id,
    account: log.account,
    model_code: log.display_model || log.model,
    task_type: log.task_type,
    status: log.status,
    cost_point: log.cost_point || 0,
    submitted_time: log.submitted_time,
    provider: log.provider,
    total_duration_seconds: log.total_duration_seconds,
    preview_thumbnail_url: log.preview_thumbnail_url,
  }))
  return { items, total: data.total || items.length }
}

// ---------- 商业 ----------
export interface AdminPlan {
  code: string
  name: string
  description?: string
  points: number
  price: number
  features?: Record<string, unknown>
  currency?: string
  max_concurrent_tasks?: number
  max_tasks_per_day?: number | null
  enabled: boolean
}

export interface PlanInput {
  code: string
  name: string
  description?: string
  points: number
  price: number
  features?: Record<string, unknown>
  currency?: string
  max_concurrent_tasks?: number
  max_tasks_per_day?: number | null
}

export async function fetchAdminPlans(params: PageParams): Promise<Paged<AdminPlan>> {
  const res = await adminFetch(`${listUrl('/billing/plans')}?${queryString(params)}`)
  const data = await unwrap<{ items: AdminPlan[]; total: number }>(res, '套餐列表加载失败')
  return { items: data.items || [], total: data.total || 0 }
}

export async function createPlan(input: PlanInput): Promise<AdminPlan> {
  return unwrap<AdminPlan>(
    await adminFetch(`${listUrl('/billing/plans')}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code: input.code,
        name: input.name,
        description: input.description,
        monthly_points: input.points,
        features: input.features,
        price_amount: input.price,
        currency: input.currency || 'CNY',
        max_concurrent_tasks: input.max_concurrent_tasks ?? 10,
        max_tasks_per_day: input.max_tasks_per_day ?? null,
      }),
    }),
    '创建套餐失败',
  )
}

export async function updatePlan(code: string, input: PlanInput): Promise<AdminPlan> {
  return unwrap<AdminPlan>(
    await adminFetch(`${listUrl(`/billing/plans/${encodeURIComponent(code)}`)}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        code: input.code,
        name: input.name,
        description: input.description,
        monthly_points: input.points,
        features: input.features,
        price_amount: input.price,
        currency: input.currency || 'CNY',
        max_concurrent_tasks: input.max_concurrent_tasks ?? 10,
        max_tasks_per_day: input.max_tasks_per_day ?? null,
      }),
    }),
    '保存套餐失败',
  )
}

export async function deletePlan(code: string): Promise<void> {
  await unwrap<Record<string, never>>(
    await adminFetch(`${listUrl(`/billing/plans/${encodeURIComponent(code)}`)}`, { method: 'DELETE' }),
    '删除套餐失败',
  )
}

export async function togglePlan(code: string): Promise<AdminPlan> {
  return unwrap<AdminPlan>(
    await adminFetch(`${listUrl(`/billing/plans/${encodeURIComponent(code)}/toggle`)}`, { method: 'PATCH' }),
    '切换套餐状态失败',
  )
}

export interface AdminPointTxn {
  id: number
  replayed?: boolean
  account: string
  transaction_no?: string
  transaction_type?: string
  related_type?: string | null
  related_id?: number | null
  change: number
  balance: number
  balance_before?: number
  operator?: { id: number; account: string; username: string } | null
  reason: string
  created_at: string
}

export interface AdminPointsSummary {
  total_consumed: number
  keyword: string
}

export async function fetchAdminPoints(params: PageParams): Promise<Paged<AdminPointTxn> & { summary?: AdminPointsSummary }> {
  const res = await adminFetch(`${listUrl('/billing/point-transactions')}?${queryString(params)}`, { signal: params.signal })
  const data = await unwrap<Paged<AdminPointTxn> & { summary?: AdminPointsSummary }>(res, '积分明细加载失败')
  return { items: data.items || [], total: data.total || 0, summary: data.summary }
}

export interface AdjustPointsInput {
  account: string
  change_amount: number
  reason: string
}

// Keep the same key for a manual retry if the response was lost. Each form
// owns its intent, so a later deliberate grant can have the same amount.
export function createPointAdjustment() {
  let pending: { body: string; key: string } | undefined
  return async (input: AdjustPointsInput): Promise<AdminPointTxn> => {
    const body = JSON.stringify(input)
    if (pending?.body !== body) pending = { body, key: crypto.randomUUID() }
    const response = await adminFetch(listUrl('/billing/point-transactions/adjust'), {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'Idempotency-Key': pending.key },
      body,
    })
    if (response.status === 404) throw new Error('未找到用户，请核对完整登录账号')
    const txn = await unwrap<AdminPointTxn>(response, '调整积分失败，请先核对流水')
    if (!txn?.id || txn.account !== input.account || txn.change !== input.change_amount ||
        !Number.isSafeInteger(txn.balance)) {
      throw new Error('无法确认调整结果，请先核对积分流水')
    }
    pending = undefined
    return txn
  }
}

export interface AdminPayment {
  credited_points: number; grant_transaction_no: string; settlement_status: string
  payment_no: string; channel: string; amount: string; currency: string; status: string
  third_party_trade_no: string; created_at: string; paid_at: string; notified_at: string
  failure_code: string; failure_message: string; last_checked_at: string; sync_error: string; settlement_source: string
}
export interface AdminOrder {
  expected_points: number; successful_payments: number; paid_amount: string
  order_no: string; account: string; amount: number; status: string; created_at: string; paid_at?: string
  points: number; subject: string; order_type: string; currency: string; credited_points: number; settlement_status: string
  payments: AdminPayment[]
  transactions: { payment_no: string; third_party_trade_no: string; transaction_no: string; type: string; change: number; balance_after: number; created_at: string }[]
}
export interface PaymentSummary { orders: number; payments: number; paid_amount: string; pending_credit: number }
export async function fetchAdminOrders(params: PageParams, filters: { status?: string; channel?: string; settlement?: string } = {}): Promise<Paged<AdminOrder> & { summary: PaymentSummary }> {
  const res = await adminFetch(`${listUrl('/billing/orders')}?${queryString(params, filters)}`, { signal: params.signal })
  return unwrap<Paged<AdminOrder> & { summary: PaymentSummary }>(res, '订单列表加载失败')
}
export async function reconcileAdminPayment(paymentNo: string): Promise<{ settlement_status: string; credited_points: number }> {
  return unwrap(await adminFetch(`${listUrl(`/billing/payments/${encodeURIComponent(paymentNo)}/reconcile`)}`, { method: 'POST' }), '支付状态同步失败')
}

export async function refundOrder(orderNo: string, reason?: string): Promise<AdminOrder> {
  return unwrap<AdminOrder>(
    await adminFetch(`${listUrl(`/billing/orders/${encodeURIComponent(orderNo)}/refund`)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ reason: reason || '' }),
    }),
    '退款失败',
  )
}

// ---------- 系统 ----------
export interface AdminConfig {
  key: string
  value: string
  description: string
  updated_at?: string
}

export async function fetchAdminConfigs(): Promise<AdminConfig[]> {
  const res = await adminFetch(`${listUrl('/system/configs')}`)
  return unwrap<AdminConfig[]>(res, '系统配置加载失败')
}

export async function saveAdminConfig(key: string, value: string): Promise<AdminConfig> {
  const res = await adminFetch(`${listUrl('/system/configs')}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ key, value }),
  })
  return unwrap<AdminConfig>(res, '保存配置失败')
}

export interface AdminOperation {
  id: number
  account: string
  action: string
  detail?: string
  created_at: string
}

export async function fetchAdminOperations(params: PageParams): Promise<Paged<AdminOperation>> {
  const res = await adminFetch(`${listUrl('/system/operations')}?${queryString(params)}`)
  const data = await unwrap<{ items: AdminOperation[]; total: number }>(res, '操作记录加载失败')
  return { items: data.items || [], total: data.total || 0 }
}

export interface DashboardSummary {
  total_users: number
  total_orders: number
  paid_orders: number
  refunded_orders: number
  order_amount: number
  total_points_issued: number
  today_orders: number
  week_orders: number
  success_tasks: number
  task_total: number
  today_revenue: number
  active_users: number
  today_tasks: number
  success_rate: number
  daily_trend: Array<{
    label: string
    revenue: number
    tasks: number
    users: number
  }>
  type_distribution: {
    image: number
    video: number
    audio: number
    text: number
  }
  alerts: {
    failed_tasks: number
    stale_tasks: number
    disabled_providers: number
    total: number
  }
}

export async function fetchDashboardSummary(): Promise<DashboardSummary> {
  const res = await adminFetch(`${listUrl('/dashboard/summary')}`)
  return unwrap<DashboardSummary>(res, '看板统计加载失败')
}

export interface ProviderUsageTotals {
  task_count: number
  success_count: number
  failed_count: number
  pending_count: number
  consumed_points: number
  total_cost_cny: string
  settled_cost_cny: string
  estimated_cost_cny: string
  missing_cost_tasks: number
  metered_cost_usd?: string
  external_cost_usd?: string
  external_request_count?: number
  uncertain_failed_tasks?: number
}
export interface ProviderUsageReport {
  items: Array<ProviderUsageTotals & { provider_code: string; provider_name: string }>
  totals: ProviderUsageTotals
  start_date: string
  end_date: string
  azure_accounting?: {
    provisional_usd_cny_rate?: string
    tariffs: Array<{ deployment: string; effective_from: string; version: string; usd_per_million: { text_input: string; image_input: string; image_output: string } }>
    external_requests: Array<{ request_id: string; occurred_on: string; description: string; cost_usd: string }>
    invoices: Array<{ month: string; invoice_cost_usd: string; metered_cost_usd: string; difference_usd: string; usd_cny_rate: string; tax_rate: string; total_cny: string }>
  }
}
export async function fetchProviderUsage(startDate = '', endDate = ''): Promise<ProviderUsageReport> {
  const query = new URLSearchParams()
  if (startDate) query.set('start_date', startDate)
  if (endDate) query.set('end_date', endDate)
  return unwrap<ProviderUsageReport>(await adminFetch(`${listUrl('/aiproviders/usage')}?${query}`), '服务商消耗与成本查询失败')
}

export interface SmsSendStatistics {
  begin_time: string
  end_time: string
  request_count: number
  success_count: number
  fee_count: number
}

export interface SmsPackageSummary {
  active_package_count: number
  package_count: number
  active_amount: number
  active_used: number
  remaining: number
  purchased_amount: number
  purchased_used: number
  purchased_remaining: number
  gift_amount: number
  gift_remaining: number
  historical_used: number
}

export interface SmsPackageItem {
  id: string
  type: 'purchased' | 'gift'
  amount: number
  used: number
  remaining: number
  status: 'active' | 'upcoming' | 'expired' | 'exhausted'
  created_at: string
  effective_at: string
  expires_at: string
}

export interface SmsOverview {
  provider: string
  sdk_app_id: string
  updated_at: string
  cache_seconds: number
  package_summary: SmsPackageSummary
  send_statistics: {
    today: SmsSendStatistics
    last_7_days: SmsSendStatistics
    last_30_days: SmsSendStatistics
  }
  packages: SmsPackageItem[]
}

export async function fetchSmsOverview(refresh = false): Promise<SmsOverview> {
  const query = refresh ? '?refresh=true' : ''
  return unwrap<SmsOverview>(
    await adminFetch(`${listUrl('/sms/overview')}${query}`),
    '短信统计加载失败',
  )
}

export interface ModuleSale { mode: 'multiplier' | 'fixed'; multiplier: string; billing_unit?: "output" | "second"; unit_price_cny: string | null }
export interface ModulePricingRow {
  model_code: string; name: string; media_type: string; module: string; revision: number
  sale: ModuleSale | null; source: string; cost_config: Record<string, unknown>; has_cost_override: boolean
  cost_basis: string; cost_source: string; currency: string; error: string | null
  sample: { params: Record<string, unknown>; cost_cny: string; sale_cny: string; points: number } | null
}
export async function fetchModulePricing(module: string, keyword = '') {
  return unwrap<{ modules: Record<string, string>; items: ModulePricingRow[] }>(await adminFetch(`${ADMIN_PREFIX}/pricing?${new URLSearchParams({ module, keyword })}`), '定价读取失败')
}
export async function saveModulePricing(module: string, code: string, input: { revision: number; sale: ModuleSale; cost_config: Record<string, unknown> | null }) {
  return unwrap<ModulePricingRow>(await adminFetch(`${ADMIN_PREFIX}/pricing/${encodeURIComponent(module)}/${encodeURIComponent(code)}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) }), '定价保存失败')
}
export interface MembershipTag { tier: 'none' | 'basic' | 'advanced' | 'team'; sales_channel: 'direct' | 'channel'; channel_code: string; channel_name: string; seats: number; expires_at: string | null; billing_period: 'monthly' | 'quarterly' | 'yearly' }
export async function fetchUserMembership(id: number) { return unwrap<MembershipTag>(await adminFetch(`${ADMIN_PREFIX}/users/${id}/membership`), '会员标签读取失败') }
export async function saveUserMembership(id: number, input: MembershipTag) { return unwrap<MembershipTag>(await adminFetch(`${ADMIN_PREFIX}/users/${id}/membership`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) }), '会员标签保存失败') }
export async function initializeMembershipPlans(seats: number, updateExisting = false) { return unwrap<{ created: string[]; updated: string[] }>(await adminFetch(`${ADMIN_PREFIX}/membership/plans/initialize`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ team_seats: seats, update_existing: updateExisting }) }), '会员套餐初始化失败') }
export interface ChannelSummary { channel_code: string; channel_name: string; recharge_amount: string; grant_points: number; consumed_points: number; orders: number }
export async function fetchChannelSummary(month: string) { return unwrap<{ month: string; items: ChannelSummary[] }>(await adminFetch(`${ADMIN_PREFIX}/membership/channel-summary?${new URLSearchParams({ month })}`), '渠道汇总读取失败') }
export async function recordFinanceSettlement(input: { user_id: number; plan_code: string; reference: string }) { return unwrap<{ order_no: string; amount: string }>(await adminFetch(`${ADMIN_PREFIX}/membership/finance-settlement`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) }), '财务收款登记失败') }

export interface MembershipDefinition { code: string; name: string; price_amount: string; monthly_points: number; features: { total_points: number; duration_months: number; membership_tier: string; seats: number } }
export async function fetchMembershipDefinitions() { return unwrap<{ plans: MembershipDefinition[] }>(await adminFetch(`${ADMIN_PREFIX}/membership/definitions`), '会员价格读取失败') }

export interface ReferralCompany { code: string; invite_code?: string; account?: string; channel_credentials?: { account: string; temporary_password: string; show_once: boolean }; company_name: string; recipient_user_id: number; landing_url: string; promotion_url: string; enabled: boolean; revision: number; user_count: number }
export interface ReferralUser { id: number; account: string; username: string; status: number; created_at: string; points_balance: number; frozen_points: number; recharge_amount: string; plan_amount: string; paid_order_count: number; last_paid_at: string | null }
export interface ReferralUserOrder { order_no: string; order_type: string; amount: string; currency: string; status: string; created_at: string; paid_at: string | null }
export async function fetchReferralUsers(code: string, offset = 0) {
  return unwrap<Paged<ReferralUser>>(await adminFetch(`${ADMIN_PREFIX}/membership/companies/${encodeURIComponent(code)}/users?${new URLSearchParams({ offset: String(offset), limit: '30' })}`), '推广用户读取失败')
}
export async function fetchReferralUserOrders(code: string, userId: number, offset = 0) {
  return unwrap<Paged<ReferralUserOrder>>(await adminFetch(`${ADMIN_PREFIX}/membership/companies/${encodeURIComponent(code)}/users/${userId}/orders?${new URLSearchParams({ offset: String(offset), limit: '20' })}`), '用户充值订单读取失败')
}
export type ReferralCompanyInput = Pick<ReferralCompany, 'company_name' | 'recipient_user_id' | 'landing_url' | 'enabled'>
export interface CommissionPolicy { revision: number; rates: Record<string, string | number> }
export interface CommissionEntry { order_no: string; order_type: string; user_id: number; account: string; company_code: string; company_name: string; recipient_user_id: number; base_amount: string; rate_percent: string; amount: string; status: string; paid_at: string }
export interface CommissionPage { items: CommissionEntry[]; total: number; pending_amount: string; cancelled_amount: string }
export async function fetchReferralCompanies() { return unwrap<{ items: ReferralCompany[] }>(await adminFetch(`${ADMIN_PREFIX}/membership/companies`), '推广公司读取失败') }
export async function saveReferralCompany(input: ReferralCompanyInput, existing?: ReferralCompany) { return unwrap<ReferralCompany>(await adminFetch(`${ADMIN_PREFIX}/membership/companies${existing ? '/' + existing.code : ''}`, { method: existing ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ company_name: input.company_name, recipient_user_id: input.recipient_user_id, landing_url: input.landing_url, enabled: input.enabled, ...(existing ? { revision: existing.revision } : {}) }) }), '推广公司保存失败') }
export async function fetchCommissionPolicy() { return unwrap<CommissionPolicy>(await adminFetch(`${ADMIN_PREFIX}/membership/commission-policy`), '分成比例读取失败') }
export async function saveCommissionPolicy(input: CommissionPolicy) { return unwrap<CommissionPolicy>(await adminFetch(`${ADMIN_PREFIX}/membership/commission-policy`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(input) }), '分成比例保存失败') }
export async function fetchCommissions(month: string, companyCode: string, offset = 0) { return unwrap<CommissionPage>(await adminFetch(`${ADMIN_PREFIX}/membership/commissions?${new URLSearchParams({ month, company_code: companyCode, offset: String(offset), limit: '30' })}`), '分成台账读取失败') }

export async function fetchSeedanceProviderRoute(
  family = "seedance2.0",
): Promise<SeedanceProviderRoute> {
  return unwrap<SeedanceProviderRoute>(
    await adminFetch(
      `${listUrl(`/model-provider-routes/${encodeURIComponent(family)}`)}`,
    ),
    "Seedance2.0服务商策略加载失败",
  );
}

export async function saveSeedanceProviderRoute(
  input: {
    enabled_provider_codes: string[];
    primary_provider_code: string;
  },
  family = "seedance2.0",
): Promise<SeedanceProviderRoute> {
  return unwrap<SeedanceProviderRoute>(
    await adminFetch(
      `${listUrl(`/model-provider-routes/${encodeURIComponent(family)}`)}`,
      {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(input),
      },
    ),
    "Seedance2.0服务商策略保存失败",
  );
}
