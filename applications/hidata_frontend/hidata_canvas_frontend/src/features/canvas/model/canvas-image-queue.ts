// Native image requests can follow private storage redirects which a fetch()
// cannot read. Keep <img> loading, but bound both first loads and fallbacks.
export const createCanvasImageQueue = (verify: () => Promise<unknown>, limit = 8) => {
  const pending = new Map<HTMLImageElement, string>()
  const active = new Map<HTMLImageElement, number>()
  const deferred = new Map<HTMLImageElement, string>()
  let resumeTimer: number | undefined
  let nextResumeAt = 0
  let disposed = false
  let cooldownUntil = 0
  let recentFailures: number[] = []
  let verification: Promise<unknown> | undefined
  let verifiedUntil = 0

  const drain = () => {
    if (disposed) return
    for (const [image, src] of pending) {
      if (active.size >= limit) break
      pending.delete(image)
      if (!image.isConnected) continue
      active.set(image, window.setTimeout(() => {
        // A stalled CDN must not hold all the slots indefinitely.
        image.removeAttribute('src')
        finish(image)
        defer(image, src)
      }, 30_000))
      image.src = src
    }
  }
  const finish = (image: HTMLImageElement) => {
    pending.delete(image)
    deferred.delete(image)
    window.clearTimeout(active.get(image))
    active.delete(image)
    drain()
  }
  const load = (image: HTMLImageElement, src: string) => {
    if (disposed || !src) return
    pending.set(image, src)
    drain()
  }
  const defer = (image: HTMLImageElement, src: string) => {
    if (disposed || !src || !image.isConnected) return
    image.alt = '图片暂时无法加载'
    deferred.set(image, src)
  }
  // Retry only after a foreground/online event. Repeated focus changes
  // share one cooldown, and leaving the viewport drops the pending retry.
  const resume = () => {
    window.clearTimeout(resumeTimer)
    if (disposed || !deferred.size || document.hidden) return
    const remaining = Math.max(cooldownUntil, nextResumeAt) - Date.now()
    if (remaining > 0) {
      resumeTimer = window.setTimeout(resume, remaining)
      return
    }
    nextResumeAt = Date.now() + 10_000
    for (const [image, src] of deferred) {
      deferred.delete(image)
      if (!image.isConnected) continue
      image.alt = ''
      delete image.dataset.authRetry
      load(image, src)
    }
  }
  const cancel = (image: HTMLImageElement) => {
    if (active.has(image)) image.removeAttribute('src')
    finish(image)
  }

  // An error event has no status. Same-origin resource timings can distinguish
  // expired sessions from overload. On older browsers sample only a few
  // unknown errors per burst before suppressing speculative retries.
  const retry = (src: string, thumbnail: boolean) => {
    const status = Number((performance.getEntriesByName(src, 'resource').at(-1) as
      (PerformanceEntry & { responseStatus?: number }) | undefined)?.responseStatus || 0)
    const now = Date.now()
    if (status === 401 || status === 403) return 'verify'
    if (status === 429 || status >= 500) cooldownUntil = now + 10_000
    if (now < cooldownUntil) return 'stop'
    if (!status) {
      recentFailures = recentFailures.filter(at => at > now - 2_000)
      recentFailures.push(now)
      if (recentFailures.length >= 4) {
        cooldownUntil = now + 10_000
        return 'stop'
      }
    }
    if (thumbnail) return 'original'
    return status ? 'stop' : 'verify'
  }

  const verifySession = () => {
    if (!verification || Date.now() >= verifiedUntil) {
      verifiedUntil = Infinity
      verification = verify().finally(() => { verifiedUntil = Date.now() + 5000 })
    }
    return verification
  }
  const dispose = () => {
    disposed = true
    window.clearTimeout(resumeTimer)
    deferred.clear()
    pending.clear()
    for (const image of active.keys()) cancel(image)
  }
  return { load, finish, cancel, retry, defer, resume, verifySession, dispose }
}

// Each element is keyed by its URL. Vue unmounts it on source changes,
// including when a card leaves the viewport or its result is replaced.
type QueueBinding = { value: ReturnType<typeof createCanvasImageQueue> }
export const canvasImage = {
  mounted(image: HTMLImageElement, { value }: QueueBinding) {
    value.load(image, image.dataset.canvasSrc || '')
  },
  beforeUnmount(image: HTMLImageElement, { value }: QueueBinding) {
    value.cancel(image)
  }
}
