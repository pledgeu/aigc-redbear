import type { SaveGraph } from './save-merge'

type IntentNode = SaveGraph['nodes'][number]

const canonical = (value: unknown) => JSON.stringify(value, (_key, item) => (
  item && typeof item === 'object' && !Array.isArray(item)
    ? Object.fromEntries(Object.keys(item).sort().map(key => [key, item[key]]))
    : item
))

// These fields are consumed by the reference/skill/image-tool resolvers.
// Task progress, media-version IDs and timestamps are receipts, not inputs.
export const canvasReferenceInputDataKeys = [
  'promptDraft', 'manualReferenceAssets', 'homeReferenceAssets',
  'skillSourceReference', 'skillExecutionSupplement', 'inpaint', 'outpaintCanvas',
  'taskMode', 'operation', 'specializedImageTool', 'imageFeatureType',
  'imageFeatureSourceId', 'videoFeatureType', 'videoFeatureSourceId',
  'subtitleSourceDuration', 'sourceNodeIds', 'sourceClips'
] as const

const referenceSourceIds = (node: IntentNode): string[] => {
  const data = node.data || {}
  const mentioned = Array.from(String(node.inputs?.prompt || '').matchAll(
    /@\{(?:参考图|参考音频|参考视频):[^|{}]+\|([^{}]+)\}/g
  ), match => match[1]!)
  return [...mentioned, data.imageFeatureSourceId, data.videoFeatureSourceId,
    ...(Array.isArray(data.sourceNodeIds) ? data.sourceNodeIds : [])]
    .filter((id): id is string => typeof id === 'string' && Boolean(id))
}

const nodeIntent = (node: IntentNode, outputPorts: string[]) => {
  const data = node.data || {}
  const outputs = node.outputs || {}
  const mediaUrl = node.outputUrl || outputs.image_url || outputs.video_url
    || outputs.audio_url || outputs.cdn || data.src || ''
  return {
    id: node.id,
    type: node.type,
    inputs: node.inputs || {},
    config: node.config || {},
    mediaUrl,
    text: (node.type === 'text' || node.type === 'scene3d') ? node.outputText || outputs.output || outputs.text || outputs.prompt_desc || '' : '',
    // Non-default ports may carry text or structured references to downstream
    // nodes. Preserve their values without comparing provider receipt fields.
    connectedOutputs: Object.fromEntries(outputPorts.map(key => [key,
      outputs[key] ?? ((node.type === 'text' || node.type === 'scene3d')
        ? node.outputText ?? outputs.output ?? node.inputs?.prompt
        : ['image_url', 'video_url', 'audio_url', 'output'].includes(key) ? mediaUrl : undefined)
    ])),
    mediaOutputs: Object.fromEntries(['image_urls', 'video_urls', 'audio_urls', 'reference_images']
      .filter(key => outputs[key] !== undefined).map(key => [key, outputs[key]])),
    uploadedSource: Boolean((data.fileName || data.mime) && !data.generatedFrom && !data.generatedInPlace
      && !String(data.src || node.outputUrl || '').includes('/uploads/')),
    data: Object.fromEntries(canvasReferenceInputDataKeys.filter(key => data[key] !== undefined).map(key => [key, data[key]]))
  }
}

const submissionIntent = (graph: SaveGraph, nodeId: string) => {
  const byId = new Map(graph.nodes.map(node => [node.id, node]))
  if (!byId.has(nodeId)) return null
  const dependencies = new Set<string>()
  const visit = (id: string) => {
    if (dependencies.has(id)) return
    dependencies.add(id)
    const node = byId.get(id)
    if (!node) return
    for (const edge of graph.edges) if (edge.target === id) visit(edge.source)
    for (const sourceId of referenceSourceIds(node)) visit(sourceId)
  }
  visit(nodeId)
  const edges = graph.edges.filter(edge => dependencies.has(edge.target)).map(edge => ({
    source: edge.source,
    target: edge.target,
    sourceOutput: edge.sourceOutput || edge.source_output || '',
    targetInput: edge.targetInput || edge.target_input || ''
  }))
  return {
    nodes: [...dependencies].sort().map(id => {
      const node = byId.get(id)
      if (!node) return { id, missing: true }
      const outputPorts = [...new Set(edges.filter(edge => edge.source === id)
        .map(edge => edge.sourceOutput).filter(Boolean))]
      return nodeIntent(node, outputPorts)
    }),
    // Reference order can determine first/last frames; do not sort the edges.
    edges
  }
}

/** A canonical save may refresh receipts, but must not change what will run. */
export const sameCanvasSubmissionIntent = (before: SaveGraph, after: SaveGraph, nodeId: string): boolean => {
  const original = submissionIntent(before, nodeId)
  return original !== null && canonical(original) === canonical(submissionIntent(after, nodeId))
}

const lifecycleNodeKeys = ['error', 'taskId', 'task_id', 'generation_task_id'] as const
const lifecycleOutputKeys = [
  'task_id', 'generation_task_id', 'status', 'generation_stage',
  'error', 'failure_terminal', 'progress', 'queue_wait_seconds'
] as const
const lifecycleDataKeys = [
  'generationRequestKey', 'generationStage', 'generationProgress', 'generationQueueWaitSeconds',
  'generationRequestedAt', 'generationStartedAt', 'generationSubmissionStartedAt',
  'generationRecoveryAttempt', 'generationPrompt', 'generationAppliedKey', 'submittedAt',
  'taskId', 'task_id', 'generation_task_id'
] as const

/** Restore a run's acknowledgement without replacing its inputs or media. */
export const replaceSubmissionLifecycle = (target: IntentNode, source?: IntentNode): void => {
  // Source may be target itself. Read every value before removing stale fields.
  const sourceNode = { ...source }
  const sourceOutputs = { ...source?.outputs }
  const sourceData = { ...source?.data }
  const replace = (to: Record<string, any>, from: Record<string, any>, keys: readonly string[]) => {
    for (const key of keys) {
      if (from[key] !== undefined) to[key] = from[key]
      else delete to[key]
    }
  }
  replace(target, sourceNode, lifecycleNodeKeys)
  target.outputs = { ...target.outputs }
  replace(target.outputs, sourceOutputs, lifecycleOutputKeys)
  target.data = { ...target.data }
  replace(target.data, sourceData, lifecycleDataKeys)
  target.status = sourceNode.status || 'idle'
}

const submissionOwner = (node: IntentNode) => ({
  key: String(node.data?.generationRequestKey || ''),
  task: String(node.taskId || node.task_id || node.outputs?.task_id || node.data?.taskId || node.data?.task_id || ''),
  generationTask: String(node.generation_task_id || node.outputs?.generation_task_id || node.data?.generation_task_id || '')
})

/** Equal content does not authorize replacing another editor's accepted run. */
export const sameCanvasSubmissionOwner = (before: IntentNode | undefined, after: IntentNode | undefined): boolean => {
  if (!before || !after) return false
  const original = submissionOwner(before), acknowledged = submissionOwner(after)
  for (const key of ['key', 'task', 'generationTask'] as const) {
    if (original[key] && acknowledged[key] && original[key] !== acknowledged[key]) return false
  }
  // A task can acquire its server ID while the same request is acknowledged.
  if (original.key && original.key === acknowledged.key) return true
  if ((original.task && original.task === acknowledged.task)
    || (original.generationTask && original.generationTask === acknowledged.generationTask)) return true
  return !Object.values(original).some(Boolean) && !Object.values(acknowledged).some(Boolean)
}

/** Clear only a definitively rejected, unaccepted run; preserve any durable task. */
export const cleanupRejectedSubmission = (nodes: IntentNode[], nodeId: string, requestKey: string): boolean => {
  const node = nodes.find(item => item.id === nodeId)
  if (!node || !requestKey || node.data?.generationRequestKey !== requestKey
    || !['pending', 'queued', 'running', 'processing'].includes(String(node.status || ''))
    || node.taskId || node.task_id || node.generation_task_id
    || node.outputs?.task_id || node.outputs?.generation_task_id
    || node.data?.taskId || node.data?.task_id || node.data?.generation_task_id) return false
  replaceSubmissionLifecycle(node)
  return true
}

/** A confirmed rejection is not an accepted job whose response was lost. */
export const markUnacceptedSubmissionFailed = (node: IntentNode, message: string): boolean => {
  if (node.taskId || node.task_id || node.generation_task_id
    || node.outputs?.task_id || node.outputs?.generation_task_id
    || node.data?.taskId || node.data?.task_id || node.data?.generation_task_id) return false
  replaceSubmissionLifecycle(node)
  node.status = 'failed'
  node.error = message
  node.data = { ...(node.data || {}), generationStage: 'submission_rejected' }
  return true
}
