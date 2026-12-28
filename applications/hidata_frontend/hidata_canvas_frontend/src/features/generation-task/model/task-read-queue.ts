// One controller per open canvas. Only receipt/status GETs share this budget.
// A long provider wait must not hold a slot or block saves and submissions.
const MAX_READS = 4

export function retryAfterMs(header?: string | null) {
  const value = header?.trim()
  if (!value) return 0
  const ms = /^\d+$/.test(value) ? Number(value) * 1000
    : /GMT$/i.test(value) ? Date.parse(value) - Date.now() : 0
  return Number.isFinite(ms) ? Math.max(0, ms) : 0
}

export function createTaskReadQueue(signal: AbortSignal) {
  const pending: Array<{ start: () => void; reject: (reason: unknown) => void }> = []
  let active = 0
  let blockedUntil = 0
  let timer: number | undefined

  signal.addEventListener('abort', () => {
    if (timer !== undefined) window.clearTimeout(timer)
    for (const job of pending.splice(0)) job.reject(signal.reason)
  }, { once: true })

  function drain() {
    if (timer !== undefined || !pending.length || signal.aborted) return
    const wait = blockedUntil - Date.now()
    if (wait > 0) {
      timer = window.setTimeout(() => {
        timer = undefined
        drain()
      }, Math.min(wait, 2_147_483_647))
      return
    }
    while (active < MAX_READS && pending.length) {
      active++
      pending.shift()!.start()
    }
  }

  return function run<T>(read: () => Promise<T>): Promise<T> {
    return new Promise((resolve, reject) => {
      signal.throwIfAborted()
      pending.push({
        reject,
        async start() {
          try {
            const value = await read()
            signal.throwIfAborted()
            resolve(value)
          } catch (error) {
            const response = error as { status?: number; retryAfterMs?: number } | null
            if (response?.status === 429 || response?.status === 503) {
              const delay = response.retryAfterMs || 1000 + Math.floor(Math.random() * 500)
              blockedUntil = Math.max(blockedUntil, Date.now() + delay)
            }
            reject(error)
          } finally {
            active--
            drain()
          }
        }
      })
      drain()
    })
  }
}
