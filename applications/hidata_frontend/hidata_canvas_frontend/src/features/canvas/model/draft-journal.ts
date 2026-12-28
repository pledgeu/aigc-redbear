const hasValidDraftNodes = (nodes: unknown) => {
  if (!Array.isArray(nodes)) return false
  const ids = new Set<string>()
  for (const node of nodes) {
    if (typeof node?.id !== 'string' || !node.id.trim() || ids.has(node.id)) return false
    ids.add(node.id)
  }
  return true
}

/** Per-editor recovery copies keep offline tabs from overwriting each other's only draft. */
export const readDraftJournal = (storage: Storage, workflowKey: string, userId: number, workflowId?: string) => {
  const entries: Array<{ key: string; raw: string; draft: any }> = []
  for (let index = 0; index < storage.length; index++) {
    const key = storage.key(index)
    if (!key?.startsWith(`${workflowKey}.pending.`)) continue
    try {
      const raw = storage.getItem(key) || ''
      const draft = JSON.parse(raw)
      if (Number(draft.userId) === userId && (workflowId === undefined || String(draft.workflowId || '') === workflowId) && draft.cloudSynced !== true
        && hasValidDraftNodes(draft.nodes)) entries.push({ key, raw, draft })
    } catch { /* Preserve unreadable bytes; they are not a usable recovery source. */ }
  }
  return entries.sort((a, b) => Number(a.draft.savedAt || 0) - Number(b.draft.savedAt || 0))
}

export const acknowledgeDraftJournal = (storage: Storage, entries: Array<[string, string]>) => {
  for (const [key, raw] of entries) {
    // Another tab may have edited its recovery copy while this save was in flight.
    if (storage.getItem(key) === raw) storage.removeItem(key)
  }
}

export const readCanvasDraft = (storage: Storage, key: string, userId: number, workflowId?: string): any | null => {
  // An empty route has no target ID; its user-scoped pointer may reference a saved canvas.
  workflowId = workflowId || undefined
  let primary: any = null
  try {
    const draft = JSON.parse(storage.getItem(key) || 'null')
    if (Number(draft?.userId) === userId && (workflowId === undefined || String(draft.workflowId || '') === workflowId)
      && hasValidDraftNodes(draft.nodes)) primary = draft
  } catch { /* Keep the damaged primary copy; try the independently written journal. */ }
  // Journal writes precede the primary write, which may fail independently.
  // An older valid primary must not overwrite the newer recovery copy.
  const pending = readDraftJournal(storage, key, userId, workflowId).at(-1)?.draft
  return pending && (!primary || primary.cloudSynced === true || Number(pending.savedAt || 0) > Number(primary.savedAt || 0))
    ? pending : primary
}

/**
 * Local draft record written on every canvas save. The session fields lead,
 * followed by the content snapshot; readers depend on these field names.
 */
export const buildCanvasDraftRecord = <Content extends object>(
  session: {
    remoteCreated: boolean
    clientWorkflowId: string
    saveSessionId: string
    saveSequence: number
    saveBaseline: unknown
    saveDeltaSupported: boolean
    saveMergeSupported: boolean
    storageVersion: number
    userId: number
    workflowId: string
  },
  content: Content,
  cloudSynced: boolean,
  savedAt: number
) => ({ ...session, ...content, cloudSynced, savedAt })

/** Whether an owned local draft holds edits the cloud copy of `workflow` lacks. */
export const isLocalDraftNewerThanWorkflow = (
  saved: any,
  workflow: any,
  currentUserId: number | null | undefined,
  storageVersion: number
) => {
  if (!saved) return false
  if (Number(saved.userId || 0) !== Number(currentUserId || 0)) return false
  if (!saved || String(saved.workflowId || '') !== String(workflow?.id || '')) return false
  if (
    Number(saved.storageVersion || 0) >= storageVersion
  ) {
    return saved.cloudSynced !== true
  }
  const savedAt = Number(saved.savedAt || 0)
  const remoteUpdatedAt = Date.parse(String(workflow?.update_time || ''))
  return savedAt > 0 && Number.isFinite(remoteUpdatedAt) && savedAt > remoteUpdatedAt
}
