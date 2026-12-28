/** Merge task progress only; keep the current graph and explicit version selections. */
import type { CanvasNode, CanvasRunNodeResult, CanvasWorkflow } from '../../../entities/canvas/model/types.ts'
import { getNodeOutputUrl } from './media-presentation.ts'
import { getMediaGenerationVersionKeys, getMediaGenerationVersions, getMediaGenerationPrompt } from './media-versions.ts'
import { persistableCanvasOutputUrl } from './workflow-persistence.ts'

/** A lost upload response can leave a dirty local draft after the file is durable. */
export const recoverCompletedCanvasUploads = (nodes: CanvasNode[], recoveredNodes: CanvasNode[]) => {
  const recoveredById = new Map(recoveredNodes.map(node => [node.id, node]))
  const completedIds: string[] = []
  for (const node of nodes) {
    if (!node.data?.uploadPending || !node.data?.uploadRecoveryId) continue
    const recovered = recoveredById.get(node.id)
    if (!recovered || recovered.type !== node.type || recovered.status !== 'succeeded'
      || recovered.data?.uploadPending !== false
      || recovered.data?.uploadRecoveryId !== node.data.uploadRecoveryId) continue
    const url = persistableCanvasOutputUrl(getNodeOutputUrl(recovered))
    if (!url) continue
    // Only upload receipt fields are authoritative; keep local layout/prompt.
    const data = { ...node.data }
    for (const key of ['fileName', 'mime', 'fileSize', 'fileId', 'ossKey', 'mediaDuration']) {
      if (recovered.data?.[key] !== undefined) data[key] = recovered.data[key]
    }
    node.data = { ...data, src: url, uploadPending: false }
    node.outputUrl = url
    node.outputs = { ...recovered.outputs }
    node.status = 'succeeded'
    delete node.error
    completedIds.push(String(node.data.uploadRecoveryId))
  }
  return completedIds
}

/** Read one terminal task without replacing the user's local graph. */
export const recoveredCanvasTaskResult = (
  workflow: CanvasWorkflow, nodeId: string, taskId: string
): CanvasRunNodeResult | undefined => {
  const node = (workflow.nodes || []).find((item: any) => item?.id === nodeId) as CanvasNode | undefined
  if (!node) return
  if (String(node.taskId || node.outputs?.task_id || '') !== taskId) return
  if (['failed', 'cancelled', 'canceled'].includes(String(node.status))) {
    const error = String(node.error || node.outputs?.error || '生成失败')
    return {
      status: 'failed', task_id: taskId, workflow_id: String(workflow.id || ''),
      generation_stage: 'failed', failure_terminal: true, error,
      // A retried node may retain its previous image. Do not return those
      // outputs as evidence that this failed generation succeeded.
      outputs: { status: 'failed', task_id: taskId, error }
    }
  }
  if (node.status !== 'succeeded') return
  const url = getNodeOutputUrl(node)
  const text = node.type === 'text' ? String(node.outputText || node.outputs?.prompt_desc || '') : ''
  if (!url && !text) return
  return {
    status: 'succeeded', task_id: taskId, workflow_id: String(workflow.id || ''),
    output_url: url, output_text: text, outputs: { ...node.outputs },
    prompt: getMediaGenerationPrompt(node) || String(node.inputs?.prompt || '')
  }
}

export const mergeRecoveredNodeResults = (
  nodes: CanvasNode[],
  recoveredNodes: CanvasNode[]
): boolean => {
  const recoveredById = new Map(
    recoveredNodes.map((node) => [node.id, node])
  )
  let changed = false
  nodes.forEach((node) => {
    // An older server asset must not replace a new file waiting in the outbox.
    if (node.data?.uploadPending && node.data?.uploadRecoveryId) return
    const recovered = recoveredById.get(node.id)
    if (!recovered) return
    // Saves and task polls complete independently. A save captured before a
    // new submission must never reattach the preceding task to that run.
    const requestKey = String(node.data?.generationRequestKey || '')
    const recoveredRequestKey = String(recovered.data?.generationRequestKey || '')
    if (requestKey && recoveredRequestKey && requestKey !== recoveredRequestKey) return
    if (requestKey && !node.taskId && node.status === 'running' && requestKey !== recoveredRequestKey) return
    const recoveredGenerationId = String(
      recovered.outputs?.generation_task_id || ''
    )
    const recoveredTaskNo = String(
      recovered.taskId
      || recovered.outputs?.task_id
      || ''
    )
    const recoveredUrl = getNodeOutputUrl(recovered)
    const localUrl = getNodeOutputUrl(node)
    const localGenerationId = String(
      node.outputs?.generation_task_id || ''
    )
    const localTaskNo = String(
      node.taskId
      || node.outputs?.task_id
      || ''
    )
    const recoveredGenerationNumber = Number(
      recoveredGenerationId
    )
    const localGenerationNumber = Number(
      localGenerationId
    )
    const hasComparableGenerationIds = Boolean(
      recoveredGenerationNumber > 0
      && localGenerationNumber > 0
    )
    const recoveredTaskIsOlder = Boolean(
      hasComparableGenerationIds
      && recoveredGenerationNumber < localGenerationNumber
    )
    const recoveredTaskIsNewer = Boolean(
      hasComparableGenerationIds
      && recoveredGenerationNumber > localGenerationNumber
    )
    const isSameGenerationTask = Boolean(
      (requestKey && requestKey === recoveredRequestKey)
      || (
        recoveredGenerationId
        && localGenerationId
        && recoveredGenerationId === localGenerationId
      )
      || (
        recoveredTaskNo
        && localTaskNo
        && recoveredTaskNo === localTaskNo
      )
    )
    const mediaVersionKeys = (
      node.type === 'image'
      || node.type === 'video'
    )
      ? getMediaGenerationVersionKeys(node)
      : null
    const localVersions = getMediaGenerationVersions(node)
    const recoveredVersions = getMediaGenerationVersions(recovered)
    const activeMediaVersion = mediaVersionKeys
      ? localVersions.find((version) => (
          version.id === String(
            node.data?.[mediaVersionKeys.active] || ''
          )
        ))
      : undefined
    const transientStatuses = new Set([
      'queued',
      'pending',
      'running',
      'processing',
      'uploading'
    ])
    // Once this task is final, an older running snapshot cannot restart it.
    if (isSameGenerationTask
      && !transientStatuses.has(String(node.status || ''))
      && transientStatuses.has(String(recovered.status || ''))) return
    const preserveExplicitMediaSelection = Boolean(
      mediaVersionKeys
      && node.data?.[mediaVersionKeys.locked]
      && !transientStatuses.has(String(node.status || '').toLowerCase())
      && activeMediaVersion
      && activeMediaVersion.url === localUrl
    )
    const sameTaskCompletedWithNewMedia = Boolean(
      recovered.status === 'succeeded'
      && isSameGenerationTask
      && recoveredUrl !== localUrl
    )
    const shouldRecoverMedia = Boolean(
      !preserveExplicitMediaSelection
      && !recoveredTaskIsOlder
      && recoveredUrl
      && (
        !localUrl
        || sameTaskCompletedWithNewMedia
        || recoveredTaskIsNewer
      )
    )
    const shouldRecoverTask = Boolean(
      !preserveExplicitMediaSelection
      && !recoveredTaskIsOlder
      && (recoveredGenerationId || recoveredTaskNo)
      && (
        recoveredTaskIsNewer
        || (!localTaskNo && requestKey && requestKey === recoveredRequestKey)
        || (
          isSameGenerationTask
          && recovered.status !== node.status
        )
      )
    )
    if (!shouldRecoverMedia && !shouldRecoverTask) return
    const mergedVersions = [
      ...localVersions.map((local) => ({
        ...local,
        prompt: local.prompt || recoveredVersions.find((version) => version.url === local.url)?.prompt || ''
      })),
      ...recoveredVersions.filter((version) => !localVersions.some((local) => local.url === version.url))
    ]
    node.outputs = {
      ...node.outputs,
      ...recovered.outputs
    }
    node.taskId = recovered.taskId || node.taskId
    node.status = recovered.status
    if (shouldRecoverMedia) {
      node.outputUrl = recoveredUrl
      node.data = {
        ...(recovered.data || {}),
        ...(node.data || {}),
        // Recover result metadata, never the server's older editor draft,
        // layout or submission identity.
        ...(mediaVersionKeys ? {
          [mediaVersionKeys.versions]: mergedVersions,
          [mediaVersionKeys.active]: mergedVersions.find((version) => version.url === recoveredUrl)?.id
        } : {}),
        src: recoveredUrl,
        ...(mediaVersionKeys
          ? { [mediaVersionKeys.locked]: false }
          : {})
      }
    }
    if (recovered.error) {
      node.error = recovered.error
    } else if (recovered.status === 'succeeded') {
      delete node.error
    }
    changed = true
  })
  return changed
}
