import { readSaveBaseline, type SaveBaseline } from './save-merge'

/**
 * Per-editor workflow session state shared by draft persistence, cloud
 * autosave and hydration.
 *
 * These values used to be independent `let` bindings inside the canvas page.
 * They are intentionally plain (non-reactive) fields: no template renders
 * them, and the autosave/reconcile code reads them synchronously at the
 * moment a save is captured. The page owns exactly one instance for its
 * lifetime, so callers that close over `session` always observe the latest
 * values (the same semantics the former closure variables had).
 *
 * Ownership:
 *  - workflow identity: `clientWorkflowId`, `workflowConfirmed`
 *  - save protocol:     `saveSessionId`, `saveSequence`, `saveBaseline`,
 *                       `saveDeltaSupported`, `saveMergeSupported`
 *  - hydration:         `hydrationContent`, `hydrationWasDirty`,
 *                       `requiresInitialRemoteSave`
 */
export interface CanvasSessionState {
  /** Local id used for drafts before the server assigns a workflow id. */
  clientWorkflowId: string
  /** The server has acknowledged that `currentWorkflowId` exists. */
  workflowConfirmed: boolean
  /** Save identity of this editor tab (see createCanvasSaveSession). */
  saveSessionId: string
  /** Last sequence number handed to a save request. */
  saveSequence: number
  /** Fingerprint of the last cloud graph this editor has acknowledged. */
  saveBaseline: SaveBaseline | null
  saveDeltaSupported: boolean
  saveMergeSupported: boolean
  /** Serialized content captured right after local/cloud hydration. */
  hydrationContent: string
  /** The hydrated local draft itself had not reached the cloud. */
  hydrationWasDirty: boolean
  /** The first remote save must run even if nothing changes afterwards. */
  requiresInitialRemoteSave: boolean
}

export const createCanvasSessionState = (
  clientWorkflowId: string,
  saveSessionId: string
): CanvasSessionState => ({
  clientWorkflowId,
  workflowConfirmed: false,
  saveSessionId,
  saveSequence: 0,
  saveBaseline: null,
  saveDeltaSupported: false,
  saveMergeSupported: false,
  hydrationContent: '',
  hydrationWasDirty: false,
  requiresInitialRemoteSave: false
})

/**
 * Session fields written at the start of every local draft record. The field
 * order is part of the stored format and must stay stable.
 */
export const canvasDraftSessionFields = (session: CanvasSessionState) => ({
  remoteCreated: session.workflowConfirmed,
  clientWorkflowId: session.clientWorkflowId,
  saveSessionId: session.saveSessionId,
  saveSequence: session.saveSequence,
  saveBaseline: session.saveBaseline,
  saveDeltaSupported: session.saveDeltaSupported,
  saveMergeSupported: session.saveMergeSupported
})

/**
 * Adopt the session part of a restored local draft. `workflowId` is the id the
 * page has just restored from the same draft.
 */
export const restoreCanvasSessionFromDraft = (
  session: CanvasSessionState,
  saved: Record<string, any>,
  workflowId: string
) => {
  session.workflowConfirmed = saved.remoteCreated !== false && Boolean(workflowId)
  session.clientWorkflowId = String(saved.clientWorkflowId || saved.workflowId || session.clientWorkflowId)
  session.saveBaseline = readSaveBaseline(saved.saveBaseline)
  session.saveDeltaSupported = saved.saveDeltaSupported === true
  session.saveMergeSupported = saved.saveMergeSupported === true
}

/** Start a brand-new (not yet created) workflow in this editor. */
export const resetCanvasSession = (session: CanvasSessionState, clientWorkflowId: string) => {
  session.workflowConfirmed = false
  session.clientWorkflowId = clientWorkflowId
  session.saveSequence = 0
  session.saveBaseline = null
  session.saveDeltaSupported = false
  session.saveMergeSupported = false
}

/** Record which save protocol the server advertised for the loaded workflow. */
export const acceptCanvasSaveCapabilities = (
  session: CanvasSessionState,
  workflow: { save_delta_supported?: unknown; save_merge_supported?: unknown }
) => {
  session.saveDeltaSupported = workflow.save_delta_supported === true
  session.saveMergeSupported = workflow.save_merge_supported === true
}

/** Remember the content that hydration produced, to detect later edits. */
export const markCanvasHydrated = (session: CanvasSessionState, content: string, wasDirty: boolean) => {
  session.hydrationContent = content
  session.hydrationWasDirty = wasDirty
}

/** Hydrated content is unchanged and was already in sync with the cloud. */
export const isCanvasHydrationSynced = (session: CanvasSessionState, content: string) => (
  !session.hydrationWasDirty && session.hydrationContent === content
)

/**
 * Optimistic-concurrency fields attached to full save and run-node payloads.
 * An absent baseline means "epoch 0, no known server tokens".
 */
export const canvasBaselineGuardFields = (baseline: SaveBaseline | null) => ({
  ...(baseline?.revision ? { revision: baseline.revision } : {}),
  save_epoch: baseline?.epoch || '0',
  save_guard: { epoch: baseline?.epoch || '0', title_token: baseline?.titleToken || '', nodes: baseline?.serverNodes || {} }
})

/** Effective workflow id for drafts and recovery: server id, else local id. */
export const canvasSessionWorkflowId = (session: CanvasSessionState, currentWorkflowId: string) => (
  currentWorkflowId || session.clientWorkflowId
)
