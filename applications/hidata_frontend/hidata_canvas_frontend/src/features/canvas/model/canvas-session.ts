import { getCachedUser } from '../../../shared/api/auth'

export type HomeCanvasHandoff = {
  id?: string
  userId?: number
  type?: 'image' | 'video' | 'music'
  prompt?: string
  autoRun?: boolean
  config?: Record<string, any>
  references?: Array<{
    url: string
    key?: string
    filename?: string
    media_type?: 'image'
  }>
  source?: string
}

export const LEGACY_CANVAS_STORAGE_KEY = 'hidataai.canvas.draft.v1'
export const CANVAS_DRAFT_STORAGE_VERSION = 2
export const CANVAS_HOME_HANDOFF_KEY = 'hidataai.canvas.home-handoff.v1'
export const CANVAS_LEAVE_SAVE_WAIT_MS = 750
export const CANVAS_LEAVE_CLOUD_SAVE_WAIT_MS = 15_000
const PORTRAIT_MENTION_NODE_PREFIX = 'portrait-asset:'

export const portraitMentionNodeId = (assetId: string) => (
  `${PORTRAIT_MENTION_NODE_PREFIX}${assetId}`
)

export const portraitAssetIdFromMention = (nodeId: string) => (
  String(nodeId || '').startsWith(PORTRAIT_MENTION_NODE_PREFIX)
    ? String(nodeId).slice(PORTRAIT_MENTION_NODE_PREFIX.length)
    : ''
)

export { createId, unique } from '../lib/identity'

export const waitWithTimeout = <T>(
  operation: Promise<T>,
  timeoutMs: number
) => new Promise<T>((resolve, reject) => {
  const timer = window.setTimeout(
    () => reject(new Error('画布云端保存响应超时')),
    timeoutMs
  )
  operation.then(
    (value) => {
      window.clearTimeout(timer)
      resolve(value)
    },
    (error) => {
      window.clearTimeout(timer)
      reject(error)
    }
  )
})

export const legacyCanvasStorageKey = () => {
  const userId = getCachedUser()?.id
  return userId ? `${LEGACY_CANVAS_STORAGE_KEY}.${userId}` : ''
}

export const canvasStorageKey = (workflowId = '') => {
  const baseKey = legacyCanvasStorageKey()
  if (!baseKey) return ''
  const draftId = String(workflowId || '').trim() || 'new'
  return `${baseKey}.workflow.${encodeURIComponent(draftId)}`
}
