/** Transport uncertainty is not evidence that a durable generation failed. */
export const isTransientTaskReadError = (error: unknown): boolean => {
  const value = error as { status?: unknown; name?: string; message?: unknown; cause?: { name?: string } } | null
  const status = Number(value?.status || 0)
  // A task GET can race a canvas write. A conflict on the POST itself
  // belongs to the submission coordinator, not the recovery loop.
  if (status) return [408, 409, 429, 500, 502, 503, 504].includes(status)
  // The SDK translates fetch errors and preserves the original exception.
  if (value?.cause?.name === 'TypeError' || value?.cause?.name === 'AbortError') return true
  const message = String(value?.message || error || '').toLowerCase()
  return value?.name === 'TypeError' || /failed to fetch|load failed|networkerror|network error|network request failed|网络|响应超时|服务[器]?内部错误/.test(message)
}

export const isTaskStatusUncertain = (node: { status?: string; data?: Record<string, any> }, stage = String(node.data?.generationStage || '')): boolean => (
  node.status === 'running'
  && ['delayed', 'status_unavailable', 'submission_unknown', 'reconciliation_required'].includes(stage)
)

/** A complete pre-acceptance rejection must stop, even when its HTTP code is 503. */
export const isUncertainSubmissionError = (error: unknown): boolean => {
  const value = error as { status?: unknown; payload?: { data?: { submission_rejected?: boolean } } } | null
  return Number(value?.status) !== 409 && value?.payload?.data?.submission_rejected !== true
    && isTransientTaskReadError(error)
}
