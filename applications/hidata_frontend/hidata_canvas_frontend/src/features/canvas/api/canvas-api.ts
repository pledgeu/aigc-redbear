import { retryAfterMs } from '../../generation-task/model/task-read-queue'
import { assetLibraryApi } from './asset-library-api'
import { submitCanvasImageTool } from './canvas-image-tasks'
import { authFetch, getCachedUser } from '../../../shared/api/auth'
import { mockEnabled } from '../../../shared/config/runtime'
import { reviewUserId } from '../../../shared/api/project-review'
import { createWorkflowSaveQueue } from '../model/workflow-session'
import type {
  CanvasWorkflowRequest
} from '@hidata/frontend-sdk/api'
import type {
  CanvasNode,
  CanvasMediaUpload,
  CanvasRunNodeResult,
  CanvasWorkflow
} from '../../../entities/canvas/model/types'

type ApiEnvelope<T> = {
  code?: number
  success?: boolean
  message?: string
  detail?: string
  data?: T
}

export type CanvasRevision = { id: number; title: string; created_at: string; reason: string; node_count: number; image_count: number; video_count: number }
export type CanvasRevisionDocument = CanvasRevision & { document: { title: string; snapshot: { nodes: CanvasNode[] } } }

// Saving includes uploading the graph and receiving its canonical snapshot.
// A fixed 12s deadline repeatedly aborted large canvases before generation.
export const canvasSaveTimeoutMs = (body: string) => Math.min(
  60_000,
  30_000 + Math.ceil(new TextEncoder().encode(body).byteLength / 65_536) * 1_000
)
const workflowSaves = createWorkflowSaveQueue()
const workflowCacheKey = (id: string) => `${getCachedUser()?.id || ''}:${reviewUserId()}:${id}`

export class CanvasApiError extends Error {
  readonly status: number
  readonly retryAfterMs: number

  readonly payload: ApiEnvelope<unknown>

  constructor(
    message: string,
    status: number,
    payload: ApiEnvelope<unknown>,
    retryAfter = 0
  ) {
    super(message)
    this.name = 'CanvasApiError'
    this.status = status
    this.retryAfterMs = retryAfter
    this.payload = payload
  }
}

const localBackendUrl = (path: string) => {
  if (
    window.location.hostname !== '127.0.0.1'
    && window.location.hostname !== 'localhost'
  ) {
    return ''
  }
  const base = (
    import.meta.env.VITE_API_BASE_URL
    || 'http://127.0.0.1:8002'
  )
  return `${base}${path}`
}

const request = async <T>(
  path: string,
  init: RequestInit = {},
  allowLocalFallback = false,
  transientRetries = 0,
  timeoutMs = 15_000
): Promise<T> => {
  const retryableStatuses = new Set([
    500,
    502,
    503,
    504
  ])
  for (
    let attempt = 0;
    attempt <= transientRetries;
    attempt += 1
  ) {
    let response: Response
    let payload: ApiEnvelope<T>
    const controller = new AbortController()
    const upstreamSignal = init.signal
    const abortFromUpstream = () => controller.abort(
      upstreamSignal?.reason
    )
    if (upstreamSignal?.aborted) abortFromUpstream()
    else upstreamSignal?.addEventListener(
      'abort',
      abortFromUpstream,
      { once: true }
    )
    let timedOut = false
    const timeout = window.setTimeout(() => {
      timedOut = true
      controller.abort()
    }, timeoutMs)
    const fetchAndRead = async (url: string) => {
      const response = await authFetch(url, { ...init, signal: controller.signal })
      // Weak connections can deliver headers and then stall halfway through JSON.
      // Keep the abort deadline alive until the complete body has been consumed.
      const payload = await response.json().catch((error) => {
        if (controller.signal.aborted) throw error
        // Gateways can return an HTML rate-limit page instead of the API envelope.
        if ((!init.method || init.method === 'GET') && [429, 503].includes(response.status)) {
          throw new CanvasApiError('Canvas 服务暂时繁忙', response.status, {}, retryAfterMs(response.headers?.get('Retry-After')))
        }
        // Proxy size limits frequently return HTML, which is still a
        // definitive rejection of this document, not a lost response.
        if (path === '/api/canvas' && (response.status === 413 || response.status === 422)) {
          throw new CanvasApiError('画布内容无效或超过保存限制', response.status, {})
        }
        // A proxy can reject a file with HTML instead of a JSON envelope.
        if (path === '/api/upload/reference' && (response.status === 413 || response.status === 415)) {
          throw new CanvasApiError('参考素材上传被拒绝', response.status, {})
        }
        throw new CanvasApiError('Canvas 服务返回不完整响应，暂时无法确认请求结果', 502, {})
      }) as ApiEnvelope<T>
      return { response, payload }
    }
    try {
      ;({ response, payload } = await fetchAndRead(path))
    } catch (error) {
      if (error instanceof CanvasApiError && (error.status === 413 || error.status === 422)) throw error
      if (timedOut) {
        if (
          attempt < transientRetries
          && !upstreamSignal?.aborted
        ) {
          await new Promise((resolve) => window.setTimeout(
            resolve,
            250 * (attempt + 1)
          ))
          continue
        }
        throw new CanvasApiError(
          path === '/api/canvas/workflows'
            ? '画布保存响应超时，暂时无法确认是否保存成功，请稍后重试'
            : '连接 Canvas 服务超时，暂时无法确认请求结果',
          408,
          {}
        )
      }
      const fallback = (
        allowLocalFallback
          ? localBackendUrl(path)
          : ''
      )
      if (fallback) {
        ;({ response, payload } = await fetchAndRead(fallback))
      } else if (
        attempt < transientRetries
        && !upstreamSignal?.aborted
      ) {
        await new Promise((resolve) => window.setTimeout(
          resolve,
          250 * (attempt + 1)
        ))
        continue
      } else {
        throw error
      }
    } finally {
      window.clearTimeout(timeout)
      upstreamSignal?.removeEventListener(
        'abort',
        abortFromUpstream
      )
    }

    const responseCode = Number(
      payload.code ?? response.status
    )
    if (
      (
        retryableStatuses.has(response.status)
        || retryableStatuses.has(responseCode)
      )
      && attempt < transientRetries
    ) {
      await new Promise((resolve) => window.setTimeout(
        resolve,
        250 * (attempt + 1)
      ))
      continue
    }
    if (response.ok && path.startsWith('/api/generation/') && payload && !('code' in payload) && !('success' in payload)) {
      return payload as T
    }
    if (
      !response.ok
      || payload.success === false
      || (
        payload.code !== undefined
        && payload.code !== 200
      )
      || payload.data === undefined
    ) {
      throw new CanvasApiError(
        payload.message
          || payload.detail
          || `请求失败（${response.status}）`,
        response.ok && responseCode >= 400 ? responseCode : response.status,
        payload,
        retryAfterMs(response.headers?.get('Retry-After'))
      )
    }
    return payload.data
  }
  throw new CanvasApiError(
    'Canvas 服务暂时不可用，请稍后重试',
    503,
    {}
  )
}

/** UI workflow names map to the independent Canvas service's canonical documents. */
const draftIds = new Map<string, string>()
const canonicalId = (id: unknown) => draftIds.get(workflowCacheKey(String(id || ''))) || (/^[1-9]\d*$/.test(String(id || '')) ? String(id) : '')
const writeDocument = (payload: CanvasWorkflowRequest & Record<string, any>, run = false) => ({
  id: canonicalId(payload.id) || undefined,
  client_id: canonicalId(payload.id) ? undefined : String(payload.id || payload.save_session_id || '') || undefined,
  // A revision belongs to the graph captured by this editor. Prefetch,
  // review, task polling or a different route must never grant write access.
  revision: canonicalId(payload.id) ? payload.revision : undefined,
  title: payload.title || '未命名画布', nodes: payload.nodes || [], edges: payload.edges || [],
  viewport: payload.viewport || {}, selected_node_id: payload.selected_node_id, zoom: payload.zoom,
  ...(run && payload.node_id ? { node_id: payload.node_id, inputs: payload.inputs || {}, expected_quote: payload.expected_quote } : {})
})
// Match the independent Canvas service's normalized document budget.
// Validate what JSON.stringify actually sends, including omitted fields.
// Tiny bodies cannot reach the value limit, even with one-digit arrays.
const checkedDocumentBody = (document: ReturnType<typeof writeDocument>) => {
  const body = JSON.stringify(document)
  const limit = Math.max(20_000, Math.min(65_536, 128 * document.nodes.length + 8 * document.edges.length))
  const reject = () => { throw new CanvasApiError('画布内容超过保存限制', 422, {}) }
  if (document.nodes.length > 500 || document.edges.length > 2000) reject()
  if (body.length < 2 * limit - 64) return body
  const { nodes, edges, viewport, zoom, selected_node_id, id } = JSON.parse(body)
  // Root, title, description, schema_version, cover_url, metadata,
  // viewport, optional selected node and revision. Count both arrays below.
  const viewKeys = new Set(Object.keys(viewport).filter(key => viewport[key] != null))
  if (zoom != null) viewKeys.add('zoom')
  let remaining = limit - 7 - viewKeys.size - Number(Boolean(selected_node_id)) - Number(Boolean(id))
  const visit = (value: unknown, depth: number) => {
    if (--remaining < 0 || depth > 12) reject()
    if (value && typeof value === 'object') {
      for (const child of Object.values(value)) visit(child, depth + 1)
    }
  }
  visit(nodes, 1)
  visit(edges, 1)
  return body
}

const freshDocument = async (id: string): Promise<CanvasWorkflow> => {
  if (mockEnabled) return (await import('../mocks/canvas-mock')).getMockCanvas(id)
  return request<CanvasWorkflow>(`/api/canvas/${encodeURIComponent(canonicalId(id) || id)}`, { cache: 'no-store' })
}
// Task recovery bypasses prefetch and never waits for a save. Only share a read
// while it is pending and the user, review scope and document revision agree.
const recoveryReads = new Map<string, Promise<CanvasWorkflow>>()
const getWorkflowForRecovery = (workflowId: string, options: { fresh?: boolean } = {}) => {
  const id = canonicalId(workflowId) || workflowId
  const key = workflowCacheKey(id)
  const pending = recoveryReads.get(key)
  if (pending && !options.fresh) return pending
  const read = freshDocument(id)
    .finally(() => { if (recoveryReads.get(key) === read) recoveryReads.delete(key) })
  recoveryReads.set(key, read)
  return read
}
const prefetches = new Map<string, { expires: number; value: Promise<CanvasWorkflow> }>()
const invalidateReads = (key: string) => {
  prefetches.delete(key)
  recoveryReads.delete(key)
}
// Once Common has acknowledged a submission, persist its ID before the
// next Canvas GET. A missing node must never look like an unaccepted POST.
const readSubmission = async (key: string, signal?: AbortSignal): Promise<CanvasRunNodeResult> => {
  const task = await request<{ task_id?: string }>(
    `/api/generation/submissions/${encodeURIComponent(key)}`, { cache: 'no-store', signal }
  )
  if (!task.task_id) throw new CanvasApiError('提交记录缺少任务标识', 502, {})
  return { status: 'running', task_id: task.task_id }
}
const revisionItem = (item: any): CanvasRevision => ({ id: item.revision, title: item.title || '', created_at: item.created_at,
  reason: item.source_type || 'autosave', node_count: item.node_count || 0, image_count: item.image_count || 0, video_count: item.video_count || 0 })
export const canvasApi = {
  quoteNode: (payload: CanvasWorkflowRequest & Record<string, any>, signal: AbortSignal) => request<import('../model/node-quote').CanvasNodeQuote>('/api/canvas/quote-node', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(writeDocument(payload, true)), signal
  }, false, 0, 20_000),
  checkPrompt: (prompt: string) => request<{ allowed: boolean }>('/api/canvas/prompt/check', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ prompt })
  }),
  getWorkflowForRecovery,
  getWorkflow: async (id: string) => {
    await workflowSaves.settled(workflowCacheKey(id))
    const entry = prefetches.get(workflowCacheKey(id)); prefetches.delete(workflowCacheKey(id))
    return entry && entry.expires > Date.now() ? structuredClone(await entry.value) : freshDocument(id)
  },
  getReviewWorkflow: async (id: string, etag = '', signal?: AbortSignal) => {
    const response = await authFetch(`/api/canvas/${encodeURIComponent(canonicalId(id) || id)}`, { signal, cache: 'no-store', headers: etag ? { 'If-None-Match': etag } : {} })
    if (response.status === 304) return { etag, workflow: null }
    const envelope = await response.json()
    if (!response.ok || !envelope.data) throw new CanvasApiError(envelope.message || '画布读取失败', response.status, envelope)
    return { etag: response.headers.get('ETag') || '', workflow: envelope.data }
  },
  prefetchWorkflow: (id: string) => {
    const key = workflowCacheKey(id)
    if (prefetches.get(key)?.expires! > Date.now()) return
    const value = freshDocument(id); prefetches.set(key, { expires: Date.now() + 30_000, value })
    void value.catch(() => prefetches.delete(key))
  },
  listWorkflows: async (limit = 20) => {
    if (mockEnabled) return (await import('../mocks/canvas-mock')).listMockCanvases(limit)
    return request<CanvasWorkflow[]>(`/api/canvas?limit=${limit}`)
  },
  listRevisions: async (id: string) => {
    const value = await request<any>(`/api/canvas/${encodeURIComponent(id)}/revisions`, { cache: 'no-store' })
    return { head_token: String(value.head_revision), items: value.items.map(revisionItem) }
  },
  getRevision: async (id: string, revision: number): Promise<CanvasRevisionDocument> => {
    const value = await request<any>(`/api/canvas/${encodeURIComponent(id)}/revisions/${revision}`, { cache: 'no-store' })
    return { ...revisionItem({ ...value, revision }), document: { title: value.document.title, snapshot: { nodes: value.document.nodes || [] } } }
  },
  restoreRevision: async (id: string, revision: number, expectedToken: string, requestId: string) => {
    const key = workflowCacheKey(id)
    return request<CanvasWorkflow>(
      `/api/canvas/${encodeURIComponent(id)}/revisions/${revision}/restore`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': requestId }, body: JSON.stringify({ expected_revision: Number(expectedToken) }) }
    ).finally(() => invalidateReads(key))
  },
  saveWorkflow: async (payload: CanvasWorkflowRequest & Record<string, any>) => {
    const id = String(payload.id || 'new')
    const key = workflowCacheKey(id)
    const document = writeDocument(payload)
    const view = payload.save_view_only === true && document.id && document.revision
      ? JSON.stringify({
          revision: document.revision, title: document.title,
          viewport: document.viewport, selected_node_id: document.selected_node_id || null
        })
      : undefined
    const body = view || checkedDocumentBody(document)
    return workflowSaves.run(key, async () => {
      if (key !== workflowCacheKey(id)) throw new CanvasApiError('画布草稿归属已变化，请重新打开画布', 409, {})
      invalidateReads(key)
      try {
        if (mockEnabled) {
          const { saveMockCanvas } = await import('../mocks/canvas-mock')
          return saveMockCanvas({ ...payload, id: payload.id ? String(payload.id) : undefined })
        }
        if (view) {
          const ack = await request<CanvasWorkflow>(`/api/canvas/${document.id}/view`, {
            method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body
          })
          if (ack?.save_view_supported !== true || String(ack.id) !== document.id
            || (ack.revision !== document.revision && ack.revision !== Number(document.revision) + 1)) {
            throw new CanvasApiError('云端未确认画布视图保存', 502, {})
          }
          return ack
        }
        const doc = await request<CanvasWorkflow>('/api/canvas', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body }, false, 1, canvasSaveTimeoutMs(body))
        if (!doc?.id || (document.id && String(doc.id) !== document.id)
          || !Number.isSafeInteger(doc.revision) || Number(doc.revision) < (document.revision || 1)
          || !Array.isArray(doc.nodes) || !Array.isArray(doc.edges)) {
          throw new CanvasApiError('云端未确认画布保存', 502, {})
        }
        if (payload.id && !document.id) draftIds.set(key, String(doc.id))
        return doc
      } finally {
        // A read started during this write may have seen the previous head.
        invalidateReads(key)
      }
    })
  },
  readDirectorModel: async (url: string): Promise<Blob> => {
    const id = /^\/api\/upload\/content\/([1-9][0-9]*)$/.exec(url)?.[1]
    if (!id) throw new Error('模型地址无效，请重新导入')
    const response = await authFetch(`/api/upload/model-content/${id}`)
    if (!response.ok) throw new Error(response.status === 404 ? '模型不存在或无权访问' : '模型读取失败，请重试')
    return response.blob()
  },
  uploadMedia: async (file: File, context: { workflowId?: string; nodeId?: string; nodeType?: string; uploadRecoveryId?: string; folderId?: string; signal?: AbortSignal } = {}) => {
    const body = new FormData(); body.append('file', file); body.append('task_type', 'canvas_reference')
    if (canonicalId(context.workflowId)) body.append('canvas_id', canonicalId(context.workflowId))
    if (context.nodeId) body.append('node_id', context.nodeId)
    if (context.nodeType) body.append('node_type', context.nodeType)
    if (context.uploadRecoveryId) body.append('upload_recovery_id', context.uploadRecoveryId)
    const uploaded = await request<CanvasMediaUpload>('/api/upload/reference', { method: 'POST', body, signal: context.signal }, false, 0, 120_000)
    if (!Number.isSafeInteger(uploaded.file_id) || uploaded.file_id <= 0) throw new CanvasApiError('上传尚未登记为用户文件，请重试', 502, {})
    if (context.folderId) await assetLibraryApi.update([uploaded.file_id], 'move', { folder_id: context.folderId })
    return uploaded
  },
  runNode: async (payload: CanvasWorkflowRequest & Record<string, any>, key: string) => {
    const cacheKey = workflowCacheKey(String(payload.id || 'new'))
    return request<CanvasRunNodeResult & { revision?: number }>('/api/canvas/run-node', { method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key }, body: checkedDocumentBody(writeDocument(payload, true)) }, false, 0, 30_000)
      .finally(() => invalidateReads(cacheKey))
  },
  getRunNodeSubmission: readSubmission,
  getImageToolSubmission: readSubmission,
  submitImageTool: (body: FormData, key: string) => submitCanvasImageTool(body, key, { request, upload: (file: File) => canvasApi.uploadMedia(file), save: canvasApi.saveWorkflow }),
  getRunNodeTask: (taskId: string, signal?: AbortSignal) => request<CanvasRunNodeResult>(`/api/canvas/tasks/${encodeURIComponent(taskId)}`, { cache: 'no-store', signal }, false, 0, 8_000)
}
