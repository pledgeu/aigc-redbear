export type GenerationTaskStage =
  | 'idle'
  | 'submitting'
  | 'provider'
  | 'recovering'
  | 'delayed'
  | 'succeeded'
  | 'failed'

const ALLOWED_TRANSITIONS: Record<
  GenerationTaskStage,
  readonly GenerationTaskStage[]
> = {
  idle: ['submitting'],
  submitting: ['provider', 'succeeded', 'failed'],
  provider: [
    'recovering',
    'delayed',
    'succeeded',
    'failed'
  ],
  recovering: [
    'provider',
    'delayed',
    'succeeded',
    'failed'
  ],
  delayed: ['recovering', 'succeeded', 'failed'],
  succeeded: ['submitting'],
  failed: ['submitting']
}

export const canTransitionGenerationTask = (
  current: GenerationTaskStage,
  next: GenerationTaskStage
) => (
  current === next
  || ALLOWED_TRANSITIONS[current].includes(next)
)

export const transitionGenerationTask = (
  current: GenerationTaskStage,
  next: GenerationTaskStage
) => {
  if (!canTransitionGenerationTask(current, next)) {
    throw new Error(
      `非法生成任务状态迁移：${current} -> ${next}`
    )
  }
  return next
}

type GenerationTaskResult = {
  status?: string
  generation_stage?: string
  reconciliation_manual_required?: boolean
  next_retry_at?: string | null
  retry_after_ms?: number | null
  failure_terminal?: boolean
  output_url?: string
  output_text?: string
  image_url?: string
  video_url?: string
  audio_url?: string
  outputs?: Record<string, unknown>
}

const boundedTaskPollDelay = (value: number, maximum = 5000) => Math.max(
  400,
  Math.min(maximum, Math.round(value))
)

export const requiresManualReconciliation = (task?: GenerationTaskResult) =>
  task?.reconciliation_manual_required === true || task?.generation_stage === 'reconciliation_required'

export const generationTaskPollDelay = (
  result: unknown,
  fallbackMs: number
) => {
  const task = (
    result && typeof result === 'object'
      ? result as GenerationTaskResult
      : {}
  )
  const directHint = Number(task.retry_after_ms)
  if (requiresManualReconciliation(task)) {
    // A foreground event must not turn human review into another burst of GETs.
    const retryAt = Date.parse(String(task.next_retry_at || ''))
    return boundedTaskPollDelay(Math.max(60_000, Number.isFinite(directHint) ? directHint : 0,
      Number.isFinite(retryAt) ? retryAt - Date.now() : 0), 2_147_483_647)
  }
  if (Number.isFinite(directHint) && directHint > 0) {
    return boundedTaskPollDelay(directHint, 2_147_483_647)
  }
  const nextRetryAt = Date.parse(
    String(task.next_retry_at || '')
  )
  if (Number.isFinite(nextRetryAt)) {
    return boundedTaskPollDelay(
      Math.max(0, nextRetryAt - Date.now()) + 250, 2_147_483_647
    )
  }
  const stageDelay: Record<string, number> = {
    persisting: 500,
    queued: 1000,
    provider: 1500,
    recovering: 2000
  }
  return boundedTaskPollDelay(
    stageDelay[String(task.generation_stage || '')]
    || fallbackMs
  )
}

export const hasGenerationTaskOutput = (
  result: GenerationTaskResult
) => Boolean(
  result.output_url
  || result.output_text
  || result.video_url
  || result.image_url
  || result.audio_url
  || result.outputs?.video_url
  || result.outputs?.image_url
  || result.outputs?.audio_url
  || result.outputs?.output
  || result.outputs?.prompt_desc
)

export const isGenerationTaskTerminal = (
  result: GenerationTaskResult
) => {
  const status = String(result.status || '').toLowerCase()
  return Boolean(
    result.failure_terminal === true
    || hasGenerationTaskOutput(result)
    // A failed/cancelled response is a terminal API contract. Recoverable
    // provider query errors must remain pending/processing on the backend;
    // asking the browser to poll a row already marked failed creates an
    // endless failed/loading oscillation and can never restart a worker.
    || ['failed', 'error', 'expired', 'cancelled', 'canceled'].includes(status)
    || ['succeeded', 'success', 'completed', 'done'].includes(status)
  )
}

// Hundreds of restored nodes can be sleeping at once. Register a single
// listener per browser event and release it when the last waiter leaves.
const foregroundWaiters = new Set<() => void>()
const wakePolls = () => {
  for (const wake of foregroundWaiters) wake()
}

function watchForeground(wake: () => void) {
  if (!foregroundWaiters.size) {
    window.addEventListener('focus', wakePolls)
    window.addEventListener('online', wakePolls)
    document.addEventListener('visibilitychange', wakePolls)
  }
  foregroundWaiters.add(wake)
  return () => {
    foregroundWaiters.delete(wake)
    if (!foregroundWaiters.size) {
      window.removeEventListener('focus', wakePolls)
      window.removeEventListener('online', wakePolls)
      document.removeEventListener('visibilitychange', wakePolls)
    }
  }
}

const waitForNextTaskPoll = (delayMs: number, signal?: AbortSignal, respectDelay = false) =>
  new Promise<void>((resolve, reject) => {
    const dueAt = Date.now() + delayMs
    let timer: number | undefined
    const cleanup = () => {
      window.clearTimeout(timer)
      signal?.removeEventListener('abort', abort)
      unwatch()
    }
    const abort = () => {
      cleanup()
      reject(signal?.reason)
    }
    const resume = () => {
      if (document.hidden) return
      cleanup()
      resolve()
    }
    const foreground = () => {
      if (!respectDelay || Date.now() >= dueAt) resume()
    }
    const unwatch = watchForeground(foreground)
    if (signal?.aborted) return abort()
    signal?.addEventListener('abort', abort, { once: true })
    timer = window.setTimeout(resume, delayMs)
  })

export const pollGenerationTask = async <T>(
  fetchTask: () => Promise<T>,
  isTerminal: (result: T) => boolean,
  options: {
    maxAttempts?: number
    initialDelayMs?: number
    intervalMs?: number
    signal?: AbortSignal
  } = {}
) => {
  const maxAttempts = options.maxAttempts || 180
  let delay = options.initialDelayMs ?? 750
  let respectDelay = false
  for (
    let attempt = 0;
    attempt < maxAttempts;
    attempt += 1
  ) {
    // Browsers heavily throttle timers in background tabs. Wake the status
    // read immediately when the user returns or the network reconnects so a
    // provider result that already finished is not left invisible in Canvas.
    await waitForNextTaskPoll(delay, options.signal, respectDelay)
    options.signal?.throwIfAborted()
    const result = await fetchTask()
    options.signal?.throwIfAborted()
    if (isTerminal(result)) return result
    const hints = result as GenerationTaskResult | undefined
    respectDelay = requiresManualReconciliation(hints) || Number(hints?.retry_after_ms) > 0 || Number.isFinite(Date.parse(hints?.next_retry_at || ''))
    delay = generationTaskPollDelay(
      result,
      attempt < 2
        ? options.initialDelayMs ?? 1500
        : options.intervalMs ?? 3000
    )
  }
  throw new Error(
    '任务等待超时，请稍后刷新画布查看结果'
  )
}
