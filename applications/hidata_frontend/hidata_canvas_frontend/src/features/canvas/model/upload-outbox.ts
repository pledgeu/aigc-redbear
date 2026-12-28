/** Files stay in IndexedDB until their durable URL has been saved in the graph. */
export type CanvasUploadRecord = { id: string; userId: number; nodeId: string; file: File; rejectedStatus?: 409 | 413 | 415 }
export type CanvasUploadStore = {
  put: (record: CanvasUploadRecord) => Promise<void>
  get: (id: string) => Promise<CanvasUploadRecord | undefined>
  remove: (id: string) => Promise<void>
}

export const createCanvasUploadStore = (): CanvasUploadStore => {
  const transact = <T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest): Promise<T> => (
    new Promise((resolve, reject) => {
      const open = indexedDB.open('hidata.canvas.uploads.v1', 1)
      let db: IDBDatabase | undefined
      let transaction: IDBTransaction | undefined
      let finished = false
      const finish = (error?: unknown, value?: T) => {
        if (finished) return
        finished = true
        clearTimeout(timeout)
        db?.close()
        if (error) reject(error)
        else resolve(value as T)
      }
      const timeout = setTimeout(() => {
        transaction?.abort()
        finish(new Error('本地素材备份超时'))
      }, 10_000)
      open.onupgradeneeded = () => open.result.createObjectStore('files', { keyPath: 'id' })
      open.onerror = () => finish(open.error || new Error('本地素材备份不可用'))
      open.onsuccess = () => {
        db = open.result
        if (finished) { db.close(); return }
        try {
          transaction = db.transaction('files', mode)
          const request = operation(transaction.objectStore('files'))
          transaction.oncomplete = () => finish(undefined, request.result)
          transaction.onabort = () => finish(transaction?.error || new Error('本地素材备份失败'))
          transaction.onerror = () => finish(transaction?.error || new Error('本地素材备份失败'))
        } catch (error) {
          finish(error)
        }
      }
    })
  )
  return {
    put: (record) => transact<void>('readwrite', (store) => store.put(record)),
    get: (id) => transact<CanvasUploadRecord | undefined>('readonly', (store) => store.get(id)),
    remove: (id) => transact<void>('readwrite', (store) => store.delete(id))
  }
}

export const createCanvasUploadOutbox = (options: {
  userId: number
  store: CanvasUploadStore
  online: () => boolean
  isCurrent: (record: CanvasUploadRecord) => boolean
  upload: (record: CanvasUploadRecord) => Promise<void>
  failed: (record: CanvasUploadRecord, error: unknown) => void
  backupFailed: () => void
  setTimer: (callback: () => void, delay: number) => number
  clearTimer: (timer: number) => void
}) => {
  type Entry = { record: CanvasUploadRecord; durable: boolean; ready: boolean; running: boolean; attempt: number; timer: number; resolve: () => void; reject: (error: unknown) => void }
  const entries = new Map<string, Entry>()
  let active = 0
  let disposed = false
  const pump = () => {
    if (disposed) return
    for (const [id, entry] of entries) {
      if (active >= 2) break
      if (!entry.ready || entry.running || entry.timer) continue
      if (!options.isCurrent(entry.record)) {
        entries.delete(id)
        entry.resolve()
        void options.store.remove(id).catch(() => undefined)
        continue
      }
      entry.running = true
      active++
      void (async () => {
        try {
          if (entry.record.rejectedStatus) throw Object.assign(new Error('素材需要更换'), { status: entry.record.rejectedStatus })
          if (!options.online()) throw new Error('网络不可用，素材等待上传')
          await options.upload(entry.record)
          entries.delete(id)
          // A storage cleanup failure must never trigger another upload.
          if (!disposed) void options.store.remove(id).catch(() => undefined)
          entry.resolve()
        } catch (error) {
          entry.reject(error)
          if (!disposed && options.isCurrent(entry.record)) {
            const status = (error as { status?: number })?.status
            if (status === 409 || status === 413 || status === 415) {
              // Keep the original file and its identity. Neither foreground
              // retries nor a restored draft can fix these bytes.
              entry.ready = false
              if (!entry.record.rejectedStatus) {
                entry.record.rejectedStatus = status
                if (entry.durable) void options.store.put(entry.record).catch(() => undefined)
              }
              if (entry.durable) entries.delete(id)
              options.failed(entry.record, error)
              return
            }
            options.failed(entry.record, error)
            entry.attempt++
            entry.timer = options.setTimer(() => {
              entry.timer = 0
              pump()
            }, Math.min(30_000, 2_000 * 2 ** Math.min(entry.attempt - 1, 4)))
          }
        } finally {
          entry.running = false
          active--
          pump()
        }
      })()
    }
  }
  const add = (record: CanvasUploadRecord, restored = false) => {
    if (record.userId !== options.userId || disposed) return Promise.resolve()
    const firstAttempt = new Promise<void>((resolve, reject) => {
      const entry: Entry = { record, durable: restored, ready: false, running: false, attempt: 0, timer: 0, resolve, reject }
      entries.set(record.id, entry)
      void (async () => {
        try {
          if (!restored) await options.store.put(record)
          entry.durable = true
        } catch {
          options.backupFailed()
        }
        entry.ready = true
        pump()
      })()
    })
    return firstAttempt
  }
  return {
    add,
    has: (id: string) => entries.has(id),
    async restore(id: string) {
      if (entries.has(id)) return
      const record = await options.store.get(id)
      if (!record || record.userId !== options.userId || !options.isCurrent(record)) return
      return record
    },
    retry() {
      for (const entry of entries.values()) {
        options.clearTimer(entry.timer)
        entry.timer = 0
      }
      pump()
    },
    hasUnprotectedFiles: () => [...entries.values()].some((entry) => !entry.durable && options.isCurrent(entry.record)),
    dispose() {
      disposed = true
      for (const entry of entries.values()) options.clearTimer(entry.timer)
    }
  }
}
