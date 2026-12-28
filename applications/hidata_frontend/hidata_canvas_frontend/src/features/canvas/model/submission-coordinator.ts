import type { SaveBaseline, SaveGraph } from './save-merge'
import { cleanupRejectedSubmission, replaceSubmissionLifecycle, sameCanvasSubmissionIntent, sameCanvasSubmissionOwner } from './submission-intent'

type Node = SaveGraph['nodes'][number]
type Receipt = { id?: string | number; save_epoch?: string; save_conflicts?: unknown[] }
type Options<W extends Receipt> = {
  capture: () => SaveGraph
  baseline: () => SaveBaseline | null
  nodes: () => Node[]
  active: () => boolean
  saveTarget: (graph: SaveGraph, baseline: SaveBaseline | null, nodeId: string) => Promise<W>
  normalize: (workflow: W) => SaveGraph
  reconcile: (workflow: W, captured: SaveGraph, baseline: SaveBaseline | null, nodeId: string, rejected?: boolean) => Promise<boolean>
  readFresh: () => Promise<W>
  saveLocal: () => void
  notifyConflict: (message: string) => void
}

const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value))
const conflictMessage = '已同步最新画布，未提交的修改已保留在本地恢复副本中；请确认节点内容后重新生成。'

/** One bounded save acknowledges canonical content before reserving a new run.
 * Never retry a paid dispatch after a conflict or reuse a pre-dispatch read.
 */
export const createCanvasSubmissionCoordinator = <W extends Receipt>(options: Options<W>) => async <T>(
  submit: () => Promise<T>, nodeId: string, beforeSubmissionNode?: Node
): Promise<T> => {
  let captured = clone(options.capture())
  let baseline = options.baseline()
  const pendingNode = captured.nodes.find(node => node.id === nodeId)
  if (!pendingNode || !options.active()) throw new Error('节点已更新，请重新选择后生成')
  const requestKey = String(pendingNode.data?.generationRequestKey || '')
  const liveNode = options.nodes().find(node => node.id === nodeId)
  const stopAfterSync = (reconciled: boolean, archived: boolean) => {
    const message = !reconciled
      ? '节点或参考内容已更新，画布同步尚未完成；请稍后重试生成。'
      : archived ? conflictMessage : '节点或参考内容已更新，已同步画布；请确认后重新生成。'
    cleanupRejectedSubmission(options.nodes(), nodeId, requestKey)
    options.saveLocal()
    options.notifyConflict(message)
    // The rejection has been handled even if synchronizing a restored epoch
    // needs another save; callers must not fail another editor's running task.
    throw Object.assign(new Error(message), { status: 409, canvasConflictReconciled: true })
  }

  try {
    const editable = clone(captured)
    // A save acknowledgement is not a task receipt. Do not persist the new
    // running/key state until the generation endpoint accepts the request.
    replaceSubmissionLifecycle(editable.nodes.find(node => node.id === nodeId)!, beforeSubmissionNode)
    const workflow = await options.saveTarget(editable, baseline, nodeId)
    if (!options.active()) throw new Error('画布已关闭，生成尚未提交')
    const remoteNode = options.normalize(workflow).nodes.find(node => node.id === nodeId)
    const sameOwner = sameCanvasSubmissionOwner(editable.nodes.find(node => node.id === nodeId), remoteNode)
      || (requestKey && remoteNode?.data?.generationRequestKey === requestKey)
    const sameEpoch = (baseline?.epoch || '0') === (workflow.save_epoch || '0')
    const reconciled = await options.reconcile(workflow, captured, baseline, nodeId)
    if (!options.active()) throw new Error('画布已关闭，生成尚未提交')
    // Reconciliation also brings in dependency edits from other tabs. Local
    // edits made during the request survive, but require a fresh user submit.
    if (!reconciled || !sameEpoch || !sameOwner || !options.nodes().includes(liveNode!)
      || !sameCanvasSubmissionIntent(captured, options.capture(), nodeId)) {
      stopAfterSync(reconciled, Boolean(workflow.save_conflicts?.length) || !sameEpoch)
    }
    replaceSubmissionLifecycle(liveNode!, pendingNode)
    options.saveLocal()
    captured = clone(options.capture())
    baseline = options.baseline()
  } catch (error: any) {
    if (error?.status === 409 && !error.canvasConflictReconciled && options.active()) {
      // Refresh the revision after a rejected save, preserving the editor's
      // local recovery copy. The next explicit click can submit fresh intent.
      options.saveLocal()
      try {
        const workflow = await options.readFresh()
        if (options.active()) {
          await options.reconcile(workflow, captured, baseline, nodeId, true)
          cleanupRejectedSubmission(options.nodes(), nodeId, requestKey)
          options.saveLocal()
          options.notifyConflict(conflictMessage)
          error.canvasConflictReconciled = true
        }
      } catch { /* Retain the original save rejection when offline. */ }
    }
    // A preflight failure cannot represent an uncertain paid submission.
    error.canvasSubmissionNotDispatched = true
    if (error?.status === 408) error.message = '画布同步超时，生成尚未提交；请稍后重试生成'
    throw error
  }

  const reconcileFresh = async (rejected = false) => {
    if (!options.active()) return false
    const workflow = await options.readFresh()
    if (!options.active()) return false
    const reconciled = await options.reconcile(workflow, captured, baseline, nodeId, rejected)
    options.saveLocal()
    return reconciled
  }
  let result: T
  try {
    result = await submit()
  } catch (error: any) {
    if (error?.status === 409) {
      try {
        if (await reconcileFresh(true)) {
          options.notifyConflict(conflictMessage)
          error.canvasConflictReconciled = true
        }
      } catch { /* Keep the original guard and local recovery copy offline. */ }
      if (options.active()) {
        cleanupRejectedSubmission(options.nodes(), nodeId, requestKey)
        options.saveLocal()
      }
    }
    throw error
  }
  try { await reconcileFresh() } catch {
    // The dispatch succeeded; a failed read must not trigger another task.
    options.saveLocal()
  }
  return result
}
