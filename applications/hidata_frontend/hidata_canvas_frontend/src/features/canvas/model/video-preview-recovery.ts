// The upload can be durable before the browser-compatible copy exists.
// Reopen only failed video elements. Never rewrite the graph or its source URL.
const delays = [1000, 2500, 6000, 12000, 25000, 45000]

const awaitingVideo = (video: HTMLVideoElement) => (
  video.isConnected && !video.played.length && (
    (video.readyState < 2 && (video.error?.code === 3 || video.error?.code === 4))
    // A supported audio track can fire loadedmetadata without any video
    // decoder. Skip a late reload if dimensions appear or playback starts.
    || (!video.error && video.paused && video.readyState >= 1
      && video.videoWidth === 0 && video.videoHeight === 0)
  )
)

export const createVideoPreviewRecovery = () => {
  const attempts = new WeakMap<HTMLVideoElement, { src: string, count: number }>()
  const pending = new Map<HTMLVideoElement, { src: string, at: number }>()
  let timer: number | undefined
  let nextSlot = 0
  let disposed = false

  // One timer per page and at most four delayed loads per second, even
  // when a tab with multiple broken previews becomes visible again.
  const schedule = () => {
    window.clearTimeout(timer)
    if (disposed || !pending.size) return
    if (document.hidden) {
      document.addEventListener('visibilitychange', schedule, { once: true })
      return
    }
    let first = Infinity
    for (const item of pending.values()) first = Math.min(first, item.at)
    timer = window.setTimeout(drain, Math.max(0, Math.max(first, nextSlot) - Date.now()))
  }

  const drain = () => {
    const now = Date.now()
    if (!document.hidden && now >= nextSlot) {
      for (const [video, item] of pending) {
        if (item.at > now) continue
        pending.delete(video)
        if (video.src !== item.src || !awaitingVideo(video)) continue
        nextSlot = now + 250
        video.load()
        break
      }
    }
    schedule()
  }

  const retry = (event: Event): boolean => {
    const video = event.currentTarget
    if (disposed || !(video instanceof HTMLVideoElement) || !awaitingVideo(video)) return false
    const src = video.src
    if (!src.startsWith(window.location.origin + '/api/upload/content/')) return false
    const url = new URL(src, window.location.href)
    if (url.origin !== window.location.origin || !/^\/api\/upload\/content\/[1-9]\d*$/.test(url.pathname)
      || url.searchParams.has('thumbnail')) return false
    if (pending.get(video)?.src === src) return true
    const last = attempts.get(video)
    const count = last?.src === src ? last.count : 0
    if (count >= delays.length) return false
    attempts.set(video, { src, count: count + 1 })
    pending.set(video, { src, at: Date.now() + delays[count]! })
    schedule()
    return true
  }

  const dispose = () => {
    disposed = true
    pending.clear()
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange', schedule)
  }
  return { retry, dispose }
}
