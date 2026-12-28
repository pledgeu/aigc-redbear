// Shared across route instances. A departing Canvas may still have a save in
// flight when the same project opens again.
const draftOwners = new Map<string, symbol>()

// A 401 removes the cached user before the router's leave guard runs. The
// mounted editor must retain its original scoped key for a last local write.
export const createCanvasDraftIdentity = (baseKey: string, userId: number) => ({
  key(workflowId = '') {
    if (!userId) return ''
    return `${baseKey}.${userId}.workflow.${encodeURIComponent(String(workflowId || '').trim() || 'new')}`
  },
  belongsTo(currentUserId: number | null) {
    return userId > 0 && (currentUserId === null || currentUserId === userId)
  }
})

export const createCanvasDraftLease = () => {
  const owner = Symbol('canvas-draft')
  return {
    claim(key: string) { if (key) draftOwners.set(key, owner) },
    owns(key: string) { return Boolean(key) && draftOwners.get(key) === owner }
  }
}

export const createWorkflowSaveQueue = () => {
  const pending = new Map<string, Promise<unknown>>()
  return {
    run<T>(key: string, save: () => Promise<T>): Promise<T> {
      const previous = pending.get(key)
      const operation = (previous || Promise.resolve()).catch(() => undefined).then(save)
      pending.set(key, operation)
      const cleanup = () => {
        if (pending.get(key) === operation) pending.delete(key)
      }
      void operation.then(cleanup, cleanup)
      return operation
    },
    async settled(key: string) {
      // A response callback can enqueue a coalesced follow-up save.
      while (pending.has(key)) {
        await pending.get(key)!.catch(() => undefined)
      }
    }
  }
}

// A route can reopen before the departing editor's request has completed.
export const canvasWorkflowSaveQueue = createWorkflowSaveQueue()

const queryText = (value: unknown) => String(Array.isArray(value) ? value[0] || '' : value || '')

export const canvasRouteInstanceKey = (route: { path: string; query: Record<string, unknown> }) => {
  // The production gateway serves /canvas/. Both spellings must remount when
  // the project changes, and keep the same instance for selection/zoom updates.
  const path = route.path.replace(/\/+$/, '') || '/'
  return `${path}:${queryText(route.query.review_user)}:${
    path === '/canvas'
      ? queryText(route.query.workflow)
      : route.query.review_user ? queryText(route.query.project) : ''
  }`
}

type SaveSession = { readonly id: string; ready: Promise<void>; next: () => number }
const tabSaveSessions = new WeakMap<object, SaveSession>()
type HoldTabLock = (name: string, acquired: (available: boolean) => Promise<void>) => Promise<void>

/** Session storage survives refresh. A document lock detects copied/duplicated tabs. */
export const createCanvasSaveSession = (storage: Pick<Storage, 'getItem' | 'setItem'>, newId: () => string, holdLock?: HoldTabLock): SaveSession => {
  const shared = holdLock && tabSaveSessions.get(storage)
  if (shared) return shared
  const key = 'hidata.canvas.save-session.v1'
  let id = newId(), sequence = 0
  try {
    const saved = JSON.parse(storage.getItem(key) || 'null')
    if (saved && typeof saved.id === 'string' && Number.isSafeInteger(saved.sequence) && saved.sequence >= 0) {
      id = saved.id
      sequence = saved.sequence
    }
    storage.setItem(key, JSON.stringify({ id, sequence }))
  } catch { /* Cloud saves still work when session storage is unavailable. */ }
  let ready = Promise.resolve()
  if (holdLock) {
    ready = new Promise<void>(resolve => {
      const claim = (): Promise<void> => holdLock(`hidata.canvas.editor.${id}`, async available => {
        if (!available) {
          id = newId()
          sequence = 0
          try { storage.setItem(key, JSON.stringify({ id, sequence })) } catch { /* In-memory fallback. */ }
          return claim()
        }
        resolve()
        // Held for the document lifetime; navigation releases the Web Lock.
        return new Promise<void>(() => {})
      })
      void claim().catch(() => resolve())
    })
  }
  const session: SaveSession = {
    get id() { return id },
    ready,
    next() {
      try {
        const saved = JSON.parse(storage.getItem(key) || 'null')
        if (saved?.id === id && Number.isSafeInteger(saved.sequence)) sequence = Math.max(sequence, saved.sequence)
      } catch { /* Use the in-memory watermark. */ }
      sequence += 1
      try { storage.setItem(key, JSON.stringify({ id, sequence })) } catch { /* Best effort. */ }
      return sequence
    }
  }
  if (holdLock) tabSaveSessions.set(storage, session)
  return session
}
