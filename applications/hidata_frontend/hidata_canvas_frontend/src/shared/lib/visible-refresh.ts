/** Refresh only visible pages, with one request in flight and focus coalescing. */
export function startVisibleRefresh(refresh: () => Promise<unknown>, intervalMs: number) {
  let stopped = false
  let running = false
  let lastStart = 0
  let timer: ReturnType<typeof setTimeout> | undefined
  const schedule = () => {
    clearTimeout(timer)
    if (!stopped && document.visibilityState === 'visible') timer = setTimeout(run, intervalMs)
  }
  const run = async () => {
    if (stopped || running || document.visibilityState !== 'visible') return
    if (Date.now() - lastStart < 2000) { schedule(); return }
    running = true
    lastStart = Date.now()
    try { await refresh() } catch { /* The page owns error presentation. */ }
    finally { running = false; schedule() }
  }
  const foreground = () => {
    clearTimeout(timer)
    if (document.visibilityState === 'visible') void run()
  }
  window.addEventListener('focus', foreground)
  window.addEventListener('online', foreground)
  document.addEventListener('visibilitychange', foreground)
  schedule()
  return () => {
    stopped = true
    clearTimeout(timer)
    window.removeEventListener('focus', foreground)
    window.removeEventListener('online', foreground)
    document.removeEventListener('visibilitychange', foreground)
  }
}
