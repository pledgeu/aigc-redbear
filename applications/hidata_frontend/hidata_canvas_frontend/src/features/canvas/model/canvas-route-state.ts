import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'
import { getCachedUser } from '../../../shared/api/auth'
import {
  CANVAS_HOME_HANDOFF_KEY,
  LEGACY_CANVAS_STORAGE_KEY,
  canvasStorageKey,
  legacyCanvasStorageKey
} from './canvas-session'
import { readCanvasDraft } from './draft-journal'

// Canvas route query flags plus the user-scoped localStorage drafts and
// handoffs that decide which workflow a canvas visit should open.

export const createCanvasRouteState = (options: {
  route: RouteLocationNormalizedLoaded
  router: Router
  draftUserId: number
}) => {
  const {
    route,
    router,
    draftUserId
  } = options

  const workflowQueryId = () => {
    const value = route.query.workflow || route.params.canvasId
    return Array.isArray(value) ? value[0] || '' : String(value || '')
  }

  const focusedNodeQueryId = () => {
    const value = route.query.node
    return Array.isArray(value) ? value[0] || '' : String(value || '')
  }

  const isNewCanvasRoute = () => {
    const value = route.query.new
    return Array.isArray(value) ? value.some(Boolean) : Boolean(value)
  }

  const hasHomeHandoff = () => {
    const raw = localStorage.getItem(CANVAS_HOME_HANDOFF_KEY)
    if (!raw) return false
    try {
      const payload = JSON.parse(raw)
      const currentUserId = Number(getCachedUser()?.id || 0)
      if (currentUserId && Number(payload?.userId || 0) === currentUserId) return true
    } catch {
      // Invalid or unscoped handoffs are unsafe to consume.
    }
    localStorage.removeItem(CANVAS_HOME_HANDOFF_KEY)
    return false
  }


  const migrateOwnedLegacyCanvasDraft = () => {
    const currentUserId = Number(getCachedUser()?.id || 0)
    if (!currentUserId) return
    const legacyKeys = [
      LEGACY_CANVAS_STORAGE_KEY,
      legacyCanvasStorageKey()
    ].filter(Boolean)
    legacyKeys.forEach((legacyKey) => {
      const raw = localStorage.getItem(legacyKey)
      if (!raw) return
      try {
        const saved = JSON.parse(raw)
        const targetKey = canvasStorageKey(
          String(saved?.workflowId || '')
        )
        if (
          targetKey
          && Number(saved?.userId || 0) === currentUserId
          && !localStorage.getItem(targetKey)
        ) {
          localStorage.setItem(targetKey, raw)
        }
      } catch {
        // Malformed or unscoped drafts are unsafe to reuse.
      } finally {
        localStorage.removeItem(legacyKey)
      }
    })
  }

  const hasPersistedCanvasDraft = () => {
    try {
      const key = canvasStorageKey('')
      if (!key) return false
      const saved = readCanvasDraft(localStorage, key, draftUserId, '')
      return Array.isArray(saved?.nodes) && saved.nodes.length > 0
    } catch {
      return false
    }
  }

  const hasPersistedCanvasWorkflow = (workflowId: string) => {
    try {
      const key = canvasStorageKey(workflowId)
      if (!key || !workflowId) return false
      const saved = readCanvasDraft(localStorage, key, draftUserId, workflowId)
      return (
        Number(saved?.userId || 0) === Number(getCachedUser()?.id || 0)
        && String(saved?.workflowId || '') === String(workflowId)
        && Array.isArray(saved?.nodes)
      )
    } catch {
      return false
    }
  }

  const clearNewCanvasRouteFlag = () => {
    if (!isNewCanvasRoute()) return
    const nextQuery = { ...route.query }
    delete nextQuery.new
    void router.replace({ path: route.path, query: nextQuery })
  }

  return {
    workflowQueryId,
    focusedNodeQueryId,
    isNewCanvasRoute,
    hasHomeHandoff,
    migrateOwnedLegacyCanvasDraft,
    hasPersistedCanvasDraft,
    hasPersistedCanvasWorkflow,
    clearNewCanvasRouteFlag
  }
}
