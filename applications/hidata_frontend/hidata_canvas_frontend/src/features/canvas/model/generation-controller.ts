import { createTaskReadQueue } from '../../generation-task/model/task-read-queue'
import type {
  CanvasNode,
  CanvasRunNodeResult
} from '../../../entities/canvas/model/types'
import {
  hasAuthSession
} from '../../../shared/api/auth'
import {
  canvasApi
} from '../api/canvas-api'
import {
  hasGenerationTaskOutput,
  requiresManualReconciliation,
  isGenerationTaskTerminal,
  pollGenerationTask
} from '../../generation-task/model/task-state-machine'
import {
  getMissingCanvasMediaMessage
} from './generation-result'
import { getMediaGenerationVersionKeys, getMediaGenerationVersions } from './media-versions'
import { recoveredCanvasTaskResult } from './workflow-recovery'
import { isSensitivePromptMessage } from './prompt-safety-notice'
import { replaceSubmissionLifecycle, markUnacceptedSubmissionFailed } from './submission-intent'
import { isTransientTaskReadError, isUncertainSubmissionError } from '../../generation-task/model/task-read-error'
import { isImageToolSubmissionActive } from './image-tools/submission-state'

type QuickGenerateOptions = {
  silent?: boolean
  /** Module-owned nodes use their saved prompt without changing the user's selection. */
  background?: boolean
}

export type CanvasTaskProgress = {
  taskId: string
  stage: string
  progress: number
  waitSeconds: number
}

type CanvasGenerationControllerOptions = {
  showTaskProgress?: (node: CanvasNode, value: CanvasTaskProgress | undefined) => void
  getWorkflowId?: () => string
  getNodes: () => CanvasNode[]
  getSelectedNode: () => CanvasNode | undefined
  getSelectedNodeId: () => string
  selectNode: (nodeId: string) => void
  getActivePrompt: () => string
  setActivePrompt: (prompt: string) => void
  readEditorPrompt: () => string
  readPersistedPrompt: (node: CanvasNode) => string
  propagateDataToNode: (nodeId: string) => void
  isCompositeResult: (
    node: CanvasNode | undefined | null
  ) => boolean
  prepareGeneration?: (node: CanvasNode) => Promise<void>
  applyAutomaticModel: (node: CanvasNode) => void
  ensureCompatibleModel: (node: CanvasNode) => void
  modelAvailabilityError: (node: CanvasNode) => string
  shouldCreateResultNode: (node: CanvasNode) => boolean
  getCreditCost: (node: CanvasNode) => number
  quoteCreditCost?: (node: CanvasNode) => Promise<number>
  getCredit: () => number
  loadWallet: () => Promise<void>
  insufficientCreditMessage: (cost: number) => string
  virtualHumanConfigError: (node: CanvasNode) => string
  videoEditConfigError: (node: CanvasNode) => string
  prepareReferenceUploads: (
    node: CanvasNode,
    silent: boolean
  ) => Promise<void>
  buildRunNodePayload: (node: CanvasNode) => any
  withSubmission: <T>(submit: () => Promise<T>, nodeId: string, beforeSubmissionNode?: CanvasNode) => Promise<T>
  prioritizeSubmission: () => void
  flushAutoSave: () => Promise<void>
  saveLocalState: () => void
  scheduleRemoteSave: () => void
  setWorkflowId: (workflowId: string) => void
  updateCachedPoint: (
    point: number | undefined
  ) => void
  createResultNode: (
    source: CanvasNode,
    result: CanvasRunNodeResult
  ) => CanvasNode
  createPendingResultNode: (source: CanvasNode) => CanvasNode
  applyResultToNode: (
    node: CanvasNode,
    result: CanvasRunNodeResult
  ) => void | Promise<void>
  userFacingError: (message: unknown) => string
  notify: (message: string) => void
  goToLogin: () => void
}

const resultRemainingPoint = (
  result: CanvasRunNodeResult
) => (
  typeof result.remaining_point === 'number'
    ? result.remaining_point
    : result.outputs?.remaining_point
)

const normalizeDeliveredTaskResult = (
  result: CanvasRunNodeResult
): CanvasRunNodeResult => {
  const status = String(result.status || '').toLowerCase()
  if (result.failure_terminal === true || ['failed', 'error', 'expired', 'cancelled', 'canceled'].includes(status)) {
    result = { ...result, status: 'failed' }
  } else if (['success', 'completed', 'done'].includes(status)) {
    result = { ...result, status: 'succeeded' }
  }
  if (
    result.status !== 'failed'
    || result.failure_terminal === true
    || !hasGenerationTaskOutput(result)
  ) {
    return result
  }
  // Result delivery wins over a stale failure snapshot. Without this
  // reconciliation Canvas used to discard a valid WaveSpeed image and mark
  // the visible node failed merely because status and output raced each other.
  const outputs: Record<string, any> = {
    ...(result.outputs || {}),
    status: 'succeeded'
  }
  delete outputs.error
  return {
    ...result,
    status: 'succeeded',
    error: undefined,
    outputs
  }
}

const configuredPortraitAssetUris = (
  node: CanvasNode
) => Array.from(new Set([
  ...(
    Array.isArray(
      node.config.ark_virtual_human_asset_ids
    )
      ? node.config.ark_virtual_human_asset_ids
      : []
  ),
  node.config.ark_virtual_human_asset_id
]
  .map((value) => String(value || '').trim())
  .filter(Boolean)
  .map((value) => (
    value.startsWith('asset://')
      ? value
      : `asset://${value}`
  ))))

const portraitSubmissionError = (
  node: CanvasNode,
  payload: any
) => {
  if (
    node.type !== 'video'
    || !['virtual', 'real'].includes(
      String(node.config.ark_portrait_mode || '')
    )
  ) return ''

  const expected = configuredPortraitAssetUris(node)
  if (!expected.length) {
    return '已启用人像参考，但没有选中可提交的人像资产，请重新选择'
  }
  const submittedNode = Array.isArray(payload?.nodes)
    ? payload.nodes.find((item: any) => item?.id === node.id)
    : undefined
  const inputs = submittedNode?.inputs && typeof submittedNode.inputs === 'object'
    ? submittedNode.inputs
    : {}
  const submitted = new Set<string>()
  const collect = (value: any) => {
    if (typeof value === 'string') {
      if (value.trim()) submitted.add(value.trim())
      return
    }
    if (!Array.isArray(value)) return
    value.forEach((item) => {
      if (typeof item === 'string') collect(item)
      else if (item && typeof item === 'object') {
        collect(item.url || item.image_url)
      }
    })
  }
  collect(submittedNode?.reference_images)
  collect(submittedNode?.reference_image_roles)
  collect(inputs.reference_images)
  collect(inputs.reference_image_roles)
  const missing = expected.filter((url) => !submitted.has(url))
  return missing.length
    ? '已选择虚拟人像，但最终提交参数未包含该人像；已停止提交以避免无效扣费，请刷新人像资产后重试'
    : ''
}

export const createCanvasGenerationController = (
  options: CanvasGenerationControllerOptions
) => {
  const activeTaskPolls = new Map<
    string,
    Promise<CanvasRunNodeResult>
  >()
  const activeSubmissionKeys = new Set<string>()
  const activeNodeRuns = new Set<string>()
  // Recovery is tab-local. A retry counter written to node.data marks the
  // shared draft dirty and can race the submitting tab's real task receipt.
  const recoveryTimers = new Map<string, { timer: number; node: CanvasNode; owner: string }>()
  const recoveryAttempts = new WeakMap<CanvasNode, number>()
  const recoveryOwner = (node: CanvasNode) => JSON.stringify([
    node.data?.generationRequestKey, node.taskId, node.data?.generationStage,
    node.data?.generationSubmissionStartedAt, node.data?.submittedAt,
    node.outputs?.task_id, node.outputs?.generation_task_id,
    node.data?.taskId, node.data?.task_id, node.data?.generation_task_id
  ])
  const activeRecoveries = new Set<string>()
  const pollController = new AbortController()
  const readTask = createTaskReadQueue(pollController.signal)
  let disposed = false
  const isCurrentNode = (node: CanvasNode, requestKey = node.data?.generationRequestKey) => (
    !disposed && options.getNodes().includes(node)
    && node.data?.generationRequestKey === requestKey
  )

  const clearNodeRecovery = (node: CanvasNode) => {
    const pending = recoveryTimers.get(node.id)
    if (pending) window.clearTimeout(pending.timer)
    recoveryTimers.delete(node.id)
    recoveryAttempts.delete(node)
  }

  const recoveryDeferred = (node: CanvasNode) => {
    const pending = recoveryTimers.get(node.id)
    if (!pending) return false
    // A restored snapshot can reuse both IDs. Its first receipt lookup must
    // not be delayed by a timer belonging to the discarded live node.
    if (pending.node === node && pending.owner === recoveryOwner(node)) return true
    clearNodeRecovery(node)
    return false
  }

  const scheduleNodeRecovery = (node: CanvasNode, waitMs?: number) => {
    if (!isCurrentNode(node) || node.status !== 'running' || recoveryDeferred(node)) return
    const attempt = (recoveryAttempts.get(node) || 0) + 1
    recoveryAttempts.set(node, attempt)
    const delay = waitMs ?? Math.min(30_000, 2_000 * (2 ** Math.min(attempt - 1, 4)))
    const timer = window.setTimeout(() => {
      recoveryTimers.delete(node.id)
      if (!document.hidden) void resumePendingCanvasTasks()
    }, delay)
    recoveryTimers.set(node.id, { timer, node, owner: recoveryOwner(node) })
  }

  const completesWithin = async (
    operation: Promise<unknown>,
    timeoutMs: number
  ) => new Promise<boolean>((resolve) => {
    let settled = false
    const finish = (completed: boolean) => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      resolve(completed)
    }
    const timer = window.setTimeout(
      () => finish(false),
      timeoutMs
    )
    operation.then(
      () => finish(true),
      () => finish(false)
    )
  })

  const waitForCanvasRunNodeTask = (
    taskId: string
  ) => {
    const existing = activeTaskPolls.get(taskId)
    if (existing) return existing
    let consecutiveReadErrors = 0
    let nextRecoveryAt = 0
    let pollFinished = false
    let recoveredResult: CanvasRunNodeResult | undefined
    let recoveryOperation: Promise<CanvasRunNodeResult | undefined> | undefined
    const pollStartedAt = Date.now()
    const recoverDeliveredResult = async () => {
      if (recoveredResult) return recoveredResult
      if (recoveryOperation) return recoveryOperation
      const workflowId = options.getWorkflowId?.()
      const node = options.getNodes().find((item) => String(item.taskId || '') === taskId)
      if (disposed || pollFinished || !workflowId || !node || Date.now() < nextRecoveryAt) return
      nextRecoveryAt = Date.now() + 30_000
      recoveryOperation = (async () => {
        try {
          const workflow = await canvasApi.getWorkflowForRecovery(workflowId)
          if (pollFinished || !isCurrentNode(node) || options.getWorkflowId?.() !== workflowId
            || node.status !== 'running' || String(node.taskId || '') !== taskId) return
          recoveredResult = recoveredCanvasTaskResult(workflow, node.id, taskId)
          return recoveredResult
        } catch {
          // Keep querying the original task; a recovery read never submits work.
          return undefined
        }
      })().finally(() => { recoveryOperation = undefined })
      return recoveryOperation
    }
    const operation = pollGenerationTask(
      async () => {
        if (disposed) throw new Error('画布已关闭')
        try {
          let result = normalizeDeliveredTaskResult(
            await readTask(() => canvasApi.getRunNodeTask(taskId, pollController.signal))
          )
          consecutiveReadErrors = 0
          if (!requiresManualReconciliation(result) && !isGenerationTaskTerminal(result) && Date.now() - pollStartedAt >= 60_000) {
            // A full workflow read can take seconds. Let task polling deliver
            // an image immediately while recovery runs once in the background.
            void recoverDeliveredResult()
            result = recoveredResult || result
          }
          const node = options.getNodes().find(
            (item) => String(item.taskId || '') === taskId
          )
          const resultStatus = String(
            result.status || ''
          ).toLowerCase()
          if (
            node && !disposed && node.status === 'running'
            && !isGenerationTaskTerminal(result)
            && ![
              'failed',
              'cancelled',
              'canceled'
            ].includes(resultStatus)
          ) {
            const startedAt = Number(node.data?.generationSubmissionStartedAt
              || node.data?.generationStartedAt || node.data?.generationRequestedAt || pollStartedAt)
            const stage = requiresManualReconciliation(result) ? 'reconciliation_required' : result.generation_stage || 'provider'
            // A successful status read can still report a very slow provider.
            // Keep receiving its result, but do not show an endless normal spinner.
            const isLongWait = Date.now() - startedAt >= 5 * 60_000
              && ['provider', 'provider_submitted', 'queued'].includes(stage)
            // Mutating node.data during polling triggers a draft, history
            // entry and full document write on every clock tick.
            options.showTaskProgress?.(node, {
              taskId,
              stage: isLongWait ? 'delayed' : stage,
              progress: Number(result.progress || 0),
              waitSeconds: Number(result.queue_wait_seconds || 0)
            })
          }
          return result
        } catch (error) {
          // The provider task is already idempotently submitted at this point.
          // A transient status-read failure must not turn a successful task into
          // a failed Canvas node or encourage the user to submit/pay again.
          if (isTransientTaskReadError(error)) {
            consecutiveReadErrors++
            if (consecutiveReadErrors >= 3) {
              const delivered = await recoverDeliveredResult()
              if (delivered) return delivered
              const node = options.getNodes().find((item) => String(item.taskId || '') === taskId)
              if (node && !disposed && node.status === 'running') {
                node.data = { ...(node.data || {}), generationStage: 'status_unavailable' }
              }
              // Release this poll after bounded read failures. Recovery uses
              // backoff and the same task ID, never another paid submission.
              throw error
            }
            return {
              status: 'running',
              task_id: taskId,
              outputs: {
                status: 'running',
                task_id: taskId
              }
            } as CanvasRunNodeResult
          }
          throw error
        }
      },
      isGenerationTaskTerminal,
      { signal: pollController.signal }
    ).finally(() => {
      pollFinished = true
      if (activeTaskPolls.get(taskId) === operation) {
        const node = options.getNodes().find(item => String(item.taskId || '') === taskId)
        if (node) options.showTaskProgress?.(node, undefined)
        activeTaskPolls.delete(taskId)
      }
    })
    activeTaskPolls.set(taskId, operation)
    return operation
  }

  const submitCanvasNode = async (
    node: CanvasNode,
    idempotencyKey: string,
    beforeSubmissionNode: CanvasNode,
    expectedQuote?: number
  ) => {
    options.prioritizeSubmission()
    activeSubmissionKeys.add(idempotencyKey)
    let dispatched = false
    try {
      return await options.withSubmission(async () => {
        if (!isCurrentNode(node, idempotencyKey)) throw new Error('节点已更新，请重新选择后生成')
        const payload = options.buildRunNodePayload(node)
        if (expectedQuote !== undefined) payload.expected_quote = expectedQuote
        const submissionError = portraitSubmissionError(
          node,
          payload
        )
        if (submissionError) throw new Error(submissionError)
        node.data = { ...(node.data || {}), generationSubmissionStartedAt: Date.now() }
        options.saveLocalState()
        dispatched = true
        return await canvasApi.runNode(
          payload,
          idempotencyKey
        )
      }, node.id, beforeSubmissionNode)
    } catch (error: any) {
      // Waiting for an earlier autosave can fail before the coordinator even
      // starts. Only an actual POST can have an uncertain submission outcome.
      if (!dispatched) {
        error.canvasSubmissionNotDispatched = true
        if (error?.status === 408) error.message = '画布同步超时，生成尚未提交；请稍后重试生成'
      }
      throw error
    } finally {
      activeSubmissionKeys.delete(idempotencyKey)
    }
  }

  const recordSubmittedTask = (
    node: CanvasNode,
    result: CanvasRunNodeResult
  ) => {
    clearNodeRecovery(node)
    options.updateCachedPoint(
      resultRemainingPoint(result)
    )
    if (result.workflow_id) {
      options.setWorkflowId(result.workflow_id)
    }
    if (result.status === 'running' && result.task_id) {
      node.taskId = result.task_id
      node.data = {
        ...(node.data || {}),
        generationStage: 'queued',
        submittedAt: Date.now()
      }
      node.outputs = {
        ...(node.outputs || {}),
        task_id: result.task_id,
        generation_task_id: result.outputs?.generation_task_id,
        status: 'running'
      }
    }
    options.saveLocalState()
  }

  const createResultNodeOnce = (
    node: CanvasNode,
    result: CanvasRunNodeResult
  ) => {
    const requestKey = String(
      node.data?.generationRequestKey || ''
    )
    if (
      requestKey
      && node.data?.generationAppliedKey === requestKey
    ) return false
    options.createResultNode(node, result)
    if (requestKey) {
      node.data = {
        ...(node.data || {}),
        generationAppliedKey: requestKey
      }
    }
    return true
  }

  const resumePendingCanvasTasks = () => {
    if (disposed) return
    if (!hasAuthSession()) return
    const pendingNodes = options.getNodes().filter(
      (node) => (
        node.status === 'running'
        && !activeNodeRuns.has(node.id)
        && !activeRecoveries.has(node.id)
        && (
          (
            node.taskId
            && !recoveryDeferred(node)
            && !activeTaskPolls.has(String(node.taskId))
          )
          || (
            !node.taskId
            && node.data?.generationRequestKey
            && !recoveryDeferred(node)
            && [
              'submitting',
              'waiting_for_uploads',
              'quoting',
              'submission_unknown',
              'recovering',
              'delayed',
              'status_unavailable'
            ].includes(String(
              node.data?.generationStage || ''
            ))
            && !activeSubmissionKeys.has(
              String(node.data.generationRequestKey)
            )
            && !isImageToolSubmissionActive(String(node.data.generationRequestKey))
          )
        )
      )
    )
    if (!pendingNodes.length) return
    const operation = Promise.allSettled(
      pendingNodes.map(async (node) => {
        activeRecoveries.add(node.id)
        const requestKey = node.data?.generationRequestKey
        // Legacy nodes can have no request key. A newer task or an already
        // reconciled terminal state must win over both late reads and errors.
        let expectedTask = node.taskId
        const stillCurrent = () => isCurrentNode(node) && node.status === 'running'
          && node.data?.generationRequestKey === requestKey && node.taskId === expectedTask
        try {
          let result: CanvasRunNodeResult
          if (node.taskId) {
            result = await waitForCanvasRunNodeTask(String(node.taskId))
          } else {
            // The original tab may still be preparing its POST. Do not write
            // intermediate recovery stages into its draft or replay the POST.
            const owner = recoveryOwner(node)
            const stillWaiting = () => isCurrentNode(node, requestKey)
              && node.status === 'running' && recoveryOwner(node) === owner
            try {
              const receipt = await readTask(async () => {
                if (!stillWaiting()) return
                return node.data?.specializedImageTool
                  ? canvasApi.getImageToolSubmission(String(requestKey), pollController.signal)
                  : canvasApi.getRunNodeSubmission(String(requestKey), pollController.signal)
              })
              if (!receipt || !stillWaiting()) return
              result = normalizeDeliveredTaskResult(receipt)
            } catch (error: any) {
              if (!stillWaiting()) return
              const data = node.data || {}
              const startedAt = Number(data.generationSubmissionStartedAt
                || data.generationStartedAt || data.generationRequestedAt || 0)
              const preparing = !data.generationSubmissionStartedAt && !data.submittedAt
                && ['waiting_for_uploads', 'quoting'].includes(data.generationStage)
              // Video uploads can wait 180s before the normal 120s POST grace.
              const grace = preparing && data.generationStage === 'waiting_for_uploads' ? 300_000 : 120_000
              const remaining = grace - Math.max(0, Date.now() - startedAt)
              if (error?.status === 404) {
                if (startedAt > 0 && remaining > 0) {
                  scheduleNodeRecovery(node, preparing ? remaining : undefined)
                  return
                }
                // Legacy aliases can carry a durable receipt even without taskId.
                if (!markUnacceptedSubmissionFailed(node, '任务未提交成功，未扣除生成积分。请确认模型和参数后重新生成。')) return
                clearNodeRecovery(node)
                options.saveLocalState()
                options.scheduleRemoteSave()
                return
              }
              if (isTransientTaskReadError(error)) {
                scheduleNodeRecovery(node)
                return
              }
              throw error
            }
            if (!stillWaiting()) return
            if (result.status === 'running' && !result.task_id) {
              scheduleNodeRecovery(node)
              return
            }
            recordSubmittedTask(node, result)
            expectedTask = node.taskId
            if (result.status === 'running' && result.task_id) {
              void options.flushAutoSave().catch(
                () => undefined
              )
              result = await waitForCanvasRunNodeTask(
                result.task_id
              )
            }
          }
          if (!stillCurrent()) return
          if (result.status === 'failed') {
            clearNodeRecovery(node)
            node.status = 'failed'
            node.error = options.userFacingError(
              result.error
              || result.outputs?.error
              || '生成失败'
            )
          } else {
            const missingMediaMessage = (
              getMissingCanvasMediaMessage(node, result)
            )
            if (missingMediaMessage) {
              clearNodeRecovery(node)
              node.status = 'failed'
              node.error = options.userFacingError(
                missingMediaMessage
              )
            } else if (
              options.shouldCreateResultNode(node)
            ) {
              clearNodeRecovery(node)
              node.status = 'succeeded'
              node.error = undefined
              createResultNodeOnce(node, result)
            } else {
              clearNodeRecovery(node)
              await options.applyResultToNode(node, result)
            }
          }
          options.saveLocalState()
          void options.flushAutoSave().catch(
            () => undefined
          )
        } catch (error: any) {
          if (!stillCurrent()) return
          const canRetryRecovery = (
            isTransientTaskReadError(error)
            || /任务等待超时/.test(String(error?.message || ''))
          )
          node.error = canRetryRecovery ? undefined : options.userFacingError(error.message || '恢复生成任务失败')
          node.data = {
            ...(node.data || {}),
            generationStage: node.taskId
              ? 'status_unavailable'
              : 'submission_unknown'
          }
          if (!canRetryRecovery) {
            node.status = 'failed'
            clearNodeRecovery(node)
          } else {
            scheduleNodeRecovery(node)
          }
          options.saveLocalState()
          options.scheduleRemoteSave()
        } finally {
          activeRecoveries.delete(node.id)
        }
      })
    ).then(() => undefined)
    return operation
  }

  const quickGenerate = async (
    nodeId: string | Event = '',
    runOptions: QuickGenerateOptions = {}
  ) => {
    if (disposed) return
    options.getNodes().forEach(
      (node) => options.propagateDataToNode(node.id)
    )
    const requestedNodeId = (
      typeof nodeId === 'string' ? nodeId : ''
    )
    let sourceNode = requestedNodeId
      ? options.getNodes().find(
          (node) => node.id === requestedNodeId
        )
      : options.getSelectedNode()
    if (!sourceNode) {
      if (!runOptions.silent) {
        options.notify('请先选择一个节点再运行生成')
      }
      return
    }
    if (options.isCompositeResult(sourceNode)) {
      if (!runOptions.silent) {
        options.notify(
          '合成结果不使用生成模型，请点击“编辑合并”调整片段'
        )
      }
      return
    }
    if (
      !runOptions.background && sourceNode.id === options.getSelectedNodeId()
    ) {
      const latestPrompt = runOptions.silent
        ? String(
            options.getActivePrompt()
            || options.readPersistedPrompt(sourceNode)
          ).trim()
        : options.readEditorPrompt().trim()
      options.setActivePrompt(latestPrompt)
      sourceNode.inputs.prompt = latestPrompt
    }
    if (sourceNode.status === 'running') {
      return
    }
    if (sourceNode.status === 'uploading') {
      return
    }
    if (activeNodeRuns.has(sourceNode.id)) {
      return
    }

    activeNodeRuns.add(sourceNode.id)
    if (!runOptions.background) options.selectNode(sourceNode.id)
    try {
      // Keep the draft and previous output intact when preflight rejects it.
      if (hasAuthSession()) {
        await canvasApi.checkPrompt(String(sourceNode.inputs.prompt || ''))
        if (!isCurrentNode(sourceNode)) return
      }
      await options.prepareGeneration?.(sourceNode)
    } catch (error: any) {
      const message = options.userFacingError(
        error?.message || '画布生成配置载入失败'
      )
      sourceNode.error = message
      if (!runOptions.silent || isSensitivePromptMessage(message)) options.notify(message)
      return
    } finally {
      activeNodeRuns.delete(sourceNode.id)
    }
    if (!isCurrentNode(sourceNode)) return
    options.applyAutomaticModel(sourceNode)
    options.ensureCompatibleModel(sourceNode)
    const modelAvailabilityError = (
      options.modelAvailabilityError(sourceNode)
    )
    if (modelAvailabilityError) {
      if (!runOptions.silent) {
        options.notify(modelAvailabilityError)
      }
      sourceNode.status = 'idle'
      sourceNode.error = modelAvailabilityError
      return
    }
    let shouldCreateResultNode = (
      options.shouldCreateResultNode(sourceNode)
    )
    let creditCost = options.getCreditCost(sourceNode)

    let pollingTask: string | undefined
    const originalNodeId = sourceNode.id
    activeNodeRuns.add(sourceNode.id)
    try {
      if (!hasAuthSession()) {
        if (!runOptions.silent) {
          options.notify('请先登录后再提交生成任务')
        }
        sourceNode.status = 'failed'
        sourceNode.error = 'Not authenticated'
        options.goToLogin()
        return
      }
      const configError = (
        options.virtualHumanConfigError(sourceNode)
        || options.videoEditConfigError(sourceNode)
      )
      if (configError) {
        options.notify(configError)
        sourceNode.status = 'failed'
        sourceNode.error = configError
        return
      }

      let beforeSubmissionNode: CanvasNode = JSON.parse(JSON.stringify(sourceNode))
      // Reserve the node while its references are being prepared so a second
      // click cannot submit a duplicate request with a different idempotency
      // key during the upload wait.
      // Preserve the displayed version before detaching the previous task.
      // Otherwise foreground recovery can poll that old task during uploads
      // or submission and toggle the new run back to succeeded.
      if (sourceNode.type === 'image' || sourceNode.type === 'video') {
        const keys = getMediaGenerationVersionKeys(sourceNode)
        sourceNode.data = {
          ...(sourceNode.data || {}),
          [keys.versions]: getMediaGenerationVersions(sourceNode),
          [keys.locked]: false
        }
      }
      // Old snapshots can carry task IDs under several compatibility aliases.
      // None of them may be mistaken for acceptance of this new request.
      replaceSubmissionLifecycle(sourceNode)
      sourceNode.status = 'running'
      sourceNode.error = undefined
      sourceNode.data = {
        ...(sourceNode.data || {}),
        generationStage: 'waiting_for_uploads',
        generationRequestedAt: Date.now(),
        generationRequestKey: (
          `canvas-${crypto.randomUUID()}`
        ),
        generationPrompt: String(sourceNode.inputs.prompt || '')
      }
      // A local thumbnail is rendered before its upload finishes. Waiting
      // here prevents a visually present reference from reaching the backend
      // before its current-account file record is available.
      await options.prepareReferenceUploads(
        sourceNode,
        Boolean(runOptions.silent)
      )
      if (!isCurrentNode(sourceNode)) return
      options.getNodes().forEach(
        (node) => options.propagateDataToNode(node.id)
      )

      sourceNode.data = {
        ...(sourceNode.data || {}),
        generationStage: options.quoteCreditCost ? 'quoting' : 'submitting',
        generationStartedAt: Date.now(),
      }
      if (options.quoteCreditCost) creditCost = await options.quoteCreditCost(sourceNode)
      if (!isCurrentNode(sourceNode)) return
      sourceNode.data = { ...(sourceNode.data || {}), generationStage: 'submitting' }
      // Wallet refresh is advisory. The backend performs the authoritative
      // atomic balance check; a slow /auth/me request must never hold a video
      // submission in the browser for minutes.
      const walletRefreshed = await completesWithin(
        options.loadWallet(),
        1_500
      )
      if (!isCurrentNode(sourceNode)) return
      if (
        walletRefreshed
        && options.getCredit() < creditCost
      ) {
        const message = (
          options.insufficientCreditMessage(
            creditCost
          )
        )
        options.notify(message)
        sourceNode.status = 'idle'
        sourceNode.error = message
        return
      }

      if (shouldCreateResultNode && (sourceNode.type === 'image' || sourceNode.type === 'video')) {
        const target = options.createPendingResultNode(sourceNode)
        replaceSubmissionLifecycle(sourceNode, beforeSubmissionNode)
        // appendResult inserts into a Vue graph. Retain its live proxy so a
        // later save that reconciles an array of proxies keeps this run current.
        sourceNode = options.getNodes().find(node => node.id === target.id) || target
        activeNodeRuns.add(target.id)
        shouldCreateResultNode = false
        beforeSubmissionNode = JSON.parse(JSON.stringify(target))
        replaceSubmissionLifecycle(beforeSubmissionNode)
        options.propagateDataToNode(target.id)
      }

      // runNode persists the target node with conflict protection before task
      // creation. Drain only the active save, not the whole dirty-save loop,
      // so submission uses current guards without indefinite autosave waits.
      options.saveLocalState()
      sourceNode.data = {
        ...(sourceNode.data || {}),
        generationPrompt: String(sourceNode.inputs.prompt || '')
      }
      const idempotencyKey = String(
        sourceNode.data?.generationRequestKey
        || `canvas-${crypto.randomUUID()}`
      )
      let result = await submitCanvasNode(
        sourceNode,
        idempotencyKey,
        beforeSubmissionNode,
        options.quoteCreditCost ? creditCost : undefined
      )
      if (!isCurrentNode(sourceNode, idempotencyKey)) return
      recordSubmittedTask(sourceNode, result)
      if (result.status === 'running' && !result.task_id) {
        sourceNode.data = {
          ...(sourceNode.data || {}),
          generationStage: 'submission_unknown'
        }
        scheduleNodeRecovery(sourceNode)
        return
      }
      if (
        result.status === 'running'
        && result.task_id
      ) {
        void options.flushAutoSave().catch(() => undefined)
        pollingTask = result.task_id
        result = await waitForCanvasRunNodeTask(pollingTask)
        if (!isCurrentNode(sourceNode, idempotencyKey)
          || sourceNode.taskId !== pollingTask || sourceNode.status !== 'running') return
        if (result.workflow_id) {
          options.setWorkflowId(result.workflow_id)
          options.saveLocalState()
        }
        options.updateCachedPoint(
          resultRemainingPoint(result)
        )
      }
      if (result.status === 'failed') {
        sourceNode.status = 'failed'
        sourceNode.error = options.userFacingError(
          result.error
          || result.outputs?.error
          || '生成失败'
        )
        if (!runOptions.silent) {
          options.notify(
            `执行失败: ${sourceNode.error}`
          )
        }
        return
      }
      const missingMediaMessage = (
        getMissingCanvasMediaMessage(
          sourceNode,
          result
        )
      )
      if (missingMediaMessage) {
        sourceNode.status = 'failed'
        sourceNode.error = options.userFacingError(
          missingMediaMessage
        )
        if (!runOptions.silent) {
          options.notify(
            `执行失败: ${sourceNode.error}`
          )
        }
        options.saveLocalState()
        await options.flushAutoSave().catch(
          () => undefined
        )
        return
      }
      if (shouldCreateResultNode) {
        sourceNode.status = 'succeeded'
        sourceNode.error = undefined
        createResultNodeOnce(sourceNode, result)
      } else {
        await options.applyResultToNode(sourceNode, result)
      }
      options.saveLocalState()
      await options.flushAutoSave().catch(
        () => undefined
      )
    } catch (error: any) {
      // Reconciliation may have restored another editor's running task. Do not
      // overwrite that state with a failure for this rejected submission.
      if (error?.canvasConflictReconciled || !isCurrentNode(sourceNode)
        || (pollingTask && (sourceNode.taskId !== pollingTask || sourceNode.status !== 'running'))) return
      const message = options.userFacingError(
        error.message
      )
      const isPollingTimeout = (
        /任务等待超时/.test(String(error?.message || ''))
        || Boolean(sourceNode.taskId && isTransientTaskReadError(error))
      )
      const isSubmissionUncertain = Boolean(
        !error?.canvasSubmissionNotDispatched
        && !sourceNode.taskId
        && sourceNode.data?.generationRequestKey
        && sourceNode.data?.generationStage === 'submitting'
        && isUncertainSubmissionError(error)
      )
      const isReferenceUploadError = (
        /素材.*(?:上传|入库|文件库)/
          .test(message)
      )
      const status = Number(error?.status || 0)
      const isRequestError = (
        status >= 400 && status < 500
      )
      if (
        (!runOptions.silent || isSensitivePromptMessage(message))
        && !isPollingTimeout
        && !isSubmissionUncertain
      ) {
        options.notify(
          isReferenceUploadError
            ? `素材错误: ${message}`
            : isRequestError
              ? `提交失败: ${message}`
              : `执行失败: ${message}`
        )
      }
      sourceNode.status = (
        isPollingTimeout || isSubmissionUncertain
          ? 'running'
          : 'failed'
      )
      sourceNode.error = (
        isPollingTimeout || isSubmissionUncertain
          ? undefined
          : message
      )
      if (isPollingTimeout || isSubmissionUncertain) {
        sourceNode.data = {
          ...(sourceNode.data || {}),
          generationStage: isSubmissionUncertain
            ? 'submission_unknown'
            : 'status_unavailable'
        }
        scheduleNodeRecovery(sourceNode)
      } else if (!sourceNode.taskId) {
        markUnacceptedSubmissionFailed(sourceNode, message)
        clearNodeRecovery(sourceNode)
      }
    } finally {
      activeNodeRuns.delete(originalNodeId)
      activeNodeRuns.delete(sourceNode.id)
      if (isCurrentNode(sourceNode)) {
        options.saveLocalState()
        options.scheduleRemoteSave()
      }
    }
  }

  return {
    waitForCanvasRunNodeTask,
    resumePendingCanvasTasks,
    disposeGenerationController: () => {
      disposed = true
      pollController.abort()
      recoveryTimers.forEach(({ timer }) => {
        window.clearTimeout(timer)
      })
      recoveryTimers.clear()
      activeNodeRuns.clear()
    },
    quickGenerate
  }
}
