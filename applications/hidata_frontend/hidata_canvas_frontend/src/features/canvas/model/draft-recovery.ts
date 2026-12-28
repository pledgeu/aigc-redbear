type DraftStorage = Pick<Storage, 'length' | 'key' | 'getItem' | 'setItem'>
export type PendingCanvasDraft = { id: string; title: string; savedAt: number }

/** Keep separate copies of uncreated projects before the shared new-project slot is reset. */
export const preserveUncreatedCanvasDraft = (storage: DraftStorage, newKey: string, userId: number, keyOf: (id: string) => string, fallbackId: () => string) => {
  const raw = storage.getItem(newKey)
  if (!raw) return
  let saved: any
  try { saved = JSON.parse(raw) } catch { return }
  if (Number(saved?.userId) !== userId || saved.workflowId || !Array.isArray(saved.nodes) || !saved.nodes.length) return
  const id = String(saved.clientWorkflowId || fallbackId())
  storage.setItem(keyOf(id), JSON.stringify({ ...saved, clientWorkflowId: id, workflowId: id, remoteCreated: false, cloudSynced: false }))
}

type DraftScanOptions = {
  yieldToMain?: () => Promise<void>
  isCancelled?: () => boolean
}

/** Discovery is optional UI: never parse all historical projects in the first-paint task. */
export const listPendingCanvasDrafts = async (
  storage: DraftStorage, prefix: string, userId: number, excludeId: string,
  { yieldToMain = () => new Promise<void>(resolve => setTimeout(resolve, 16)), isCancelled = () => false }: DraftScanOptions = {}
): Promise<PendingCanvasDraft[]> => {
  const drafts: PendingCanvasDraft[] = []
  await yieldToMain()
  if (isCancelled()) return []
  // Snapshot keys, not multi-MB values. Other tabs may remove entries while we yield.
  const keys: string[] = []
  for (let index = 0; index < storage.length; index++) {
    if (index > 0 && index % 100 === 0) {
      await yieldToMain()
      if (isCancelled()) return []
    }
    const key = storage.key(index)
    if (key?.startsWith(prefix)) keys.push(key)
  }
  let batchStart = performance.now()
  let batchCount = 0
  for (const key of keys) {
    if (isCancelled()) return []
    if (batchCount >= 4 || performance.now() - batchStart >= 8) {
      await yieldToMain()
      if (isCancelled()) return []
      batchStart = performance.now()
      batchCount = 0
    }
    batchCount++
    try {
      const saved = JSON.parse(storage.getItem(key) || 'null')
      const id = String(saved?.workflowId || '')
      if (!id || id === excludeId || Number(saved.userId) !== userId || saved.remoteCreated !== false || !Array.isArray(saved.nodes) || !saved.nodes.length) continue
      drafts.push({ id, title: String(saved.title || '未命名画布'), savedAt: Number(saved.savedAt || 0) })
    } catch { /* Leave an unreadable draft intact for recovery. */ }
  }
  const latest = new Map<string, PendingCanvasDraft>()
  for (const draft of drafts) {
    if (!latest.has(draft.id) || draft.savedAt > latest.get(draft.id)!.savedAt) latest.set(draft.id, draft)
  }
  return [...latest.values()].sort((left, right) => right.savedAt - left.savedAt)
}
