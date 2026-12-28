import { clearLegacySpeechFields } from './catalog-fields.ts'
import type {
  CanvasNode,
  CanvasNodeType
} from '../../../entities/canvas/model/types'
import {
  defaultSystemSpeaker,
  nodeDefinitions
} from './generation-catalog'
import { safeMentionLabel } from './prompt-document'
import type {
  CanvasEdge
} from '../../../entities/canvas/model/types'

type PersistedNodeInputs = (
  node: Partial<CanvasNode> | Record<string, any>
) => Record<string, any>

const stableCanvasMediaUrl = (value: unknown) => {
  if (typeof value !== 'string') return ''
  const normalized = value.trim()
  if (!normalized || /^(?:blob|data):/i.test(normalized)) return ''
  return (
    /^https?:\/\//i.test(normalized)
    || normalized.startsWith('/api/upload/content/')
    || normalized.startsWith('/api/upload/image-content')
    || normalized.startsWith('/api/upload/media-content')
    || normalized.startsWith('asset://')
  ) ? normalized : ''
}

const nodeStableCanvasMediaUrl = (node: Partial<CanvasNode>) => (
  [
    node.outputUrl,
    node.outputs?.image_url,
    node.outputs?.video_url,
    node.outputs?.audio_url,
    node.outputs?.cdn,
    ...(node.type === 'text'
      ? []
      : [node.outputs?.output]),
    node.data?.src
  ].map(stableCanvasMediaUrl).find(Boolean) || ''
)

export const normalizeCanvasPortIds = (
  value: unknown,
  fallback: string[] = []
): string[] => {
  if (!Array.isArray(value)) return [...fallback]
  const normalized = value
    .map((item) => {
      if (typeof item === 'string') return item.trim()
      if (!item || typeof item !== 'object') return ''
      const port = item as Record<string, unknown>
      return String(
        port.id
        || port.port_id
        || port.name
        || ''
      ).trim()
    })
    .filter(Boolean)
  return normalized.length
    ? Array.from(new Set(normalized))
    : [...fallback]
}

const legacyEdgeEndpoint = (value: unknown) => {
  if (typeof value === 'string') {
    return { nodeId: value.trim(), portId: '' }
  }
  if (!value || typeof value !== 'object') {
    return { nodeId: '', portId: '' }
  }
  const endpoint = value as Record<string, unknown>
  return {
    nodeId: String(
      endpoint.node_id
      || endpoint.nodeId
      || endpoint.id
      || ''
    ).trim(),
    portId: String(
      endpoint.port_id
      || endpoint.portId
      || endpoint.port
      || ''
    ).trim()
  }
}

export const hydrateCanvasWorkflowEdges = (
  rawEdges: unknown[]
): CanvasEdge[] => rawEdges.flatMap((rawEdge, index) => {
  if (!rawEdge || typeof rawEdge !== 'object') return []
  const edge = rawEdge as Record<string, any>
  const source = legacyEdgeEndpoint(
    edge.source ?? edge.from
  )
  const target = legacyEdgeEndpoint(
    edge.target ?? edge.to
  )
  if (!source.nodeId || !target.nodeId) return []
  return [{
    id: String(
      edge.id || `edge-legacy-${index}`
    ),
    source: source.nodeId,
    target: target.nodeId,
    sourceOutput: String(
      edge.sourceOutput
      || edge.source_output
      || source.portId
      || ''
    ),
    targetInput: String(
      edge.targetInput
      || edge.target_input
      || target.portId
      || ''
    )
  }]
})

/**
 * Legacy uploads only had an in-memory Promise. New uploads carry a recovery
 * ID whose file is restored from IndexedDB, so leave those pending states alone.
 * Older snapshots can retain the flag after a durable URL was produced. Repair
 * that harmless stale state, while keeping genuinely interrupted uploads
 * failed and explicit instead of submitting an empty/blob reference.
 */
export const repairStaleCanvasUploadState = (
  node: CanvasNode
) => {
  if (!node.data?.uploadPending) return false
  if (node.data?.uploadRecoveryId) return false
  const stableUrl = nodeStableCanvasMediaUrl(node)
  if (!stableUrl) {
    if (node.status === 'uploading') node.status = 'failed'
    node.error = node.error
      || '素材上传因页面刷新或服务更新中断，请重新上传'
    return false
  }
  node.data = {
    ...(node.data || {}),
    src: stableUrl,
    uploadPending: false
  }
  node.outputUrl = stableUrl
  const hasUploadError = /上传|upload/i.test(
    String(node.error || '')
  )
  if (
    node.status === 'uploading'
    || (node.status === 'failed' && hasUploadError)
  ) {
    node.status = 'succeeded'
  }
  if (hasUploadError) {
    delete node.error
  }
  return true
}

/**
 * Older Canvas builds persisted `running/submitting` before run-node returned,
 * but did not persist a task id or idempotency key. The backend reconciles any
 * real task into the workflow before hydration; if both identities are still
 * absent here, the browser has nothing safe to poll or reissue. Surface an
 * actionable failure instead of restoring an endless loading overlay.
 */
export const repairInterruptedCanvasGenerationState = (
  node: CanvasNode
) => {
  if (node.status !== 'running') return false
  const taskId = String(
    node.taskId
    || node.outputs?.task_id
    || ''
  ).trim()
  const requestKey = String(
    node.data?.generationRequestKey
    || ''
  ).trim()
  if (taskId || requestKey) return false

  node.status = 'failed'
  node.error = (
    '任务状态异常，请检查生成结果；'
    + '如未生成，可重新提交'
  )
  node.data = {
    ...(node.data || {}),
    generationStage: 'submission_interrupted'
  }
  return true
}

export const normalizeCanvasNodeType = (
  value: unknown,
  fallback: CanvasNodeType = 'image'
): CanvasNodeType => {
  const type = String(value || '')
    .trim()
    .toLowerCase()
  if (['scene3d', '3d', '3d-make'].includes(type)) return 'scene3d'
  if (
    type === 'text'
    || type === 'prompt'
    || type.includes('text')
  ) return 'text'
  if (
    type === 'music'
    || type === 'audio'
    || type === 'sound'
    || type === 'speech'
    || type === 'tts'
    || type.includes('audio')
  ) return 'music'
  if (
    type === 'video'
    || type.includes('video')
    || type === 'movie'
  ) return 'video'
  if (
    type === 'image'
    || type.includes('image')
    || type === 'photo'
  ) return 'image'
  return fallback
}

export const hydrateCanvasWorkflowNodes = (
  rawNodes: any[],
  persistedNodeInputs: PersistedNodeInputs
): CanvasNode[] => rawNodes.map((rawNode) => {
  const type = rawNode?.type === 'text' && rawNode?.config?.output_mode === 'scene3d'
    ? 'scene3d'
    : normalizeCanvasNodeType(rawNode?.type, 'image')
  const definition = nodeDefinitions[type]
  const config = {
    ...(type === 'scene3d' ? { output_mode: 'scene3d', scene3d_mode: 'make', max_tokens: 16384, reasoning_effort: 'low' } : {}),
    model: '',
    ratio: '16:9',
    resolution: type === 'video'
      ? '720p'
      : type === 'image'
        ? '2k'
        : '',
    imageEditMode: 'generate',
    generation_mode: 'omni_reference',
    generation_mode_manual: true,
    generate_audio: type === 'video',
    duration: 5,
    frame_rate: 24,
    voice: '中文女声',
    speaker: defaultSystemSpeaker,
    voice_prompt: '',
    ...(type === 'music' ? { output_format: 'mp3' } : {}),
    sample_rate: 24000,
    bit_rate: 64000,
    speed: Number(
      rawNode?.config?.speed
      ?? rawNode?.config?.ttsSpeed
      ?? 1
    ),
    volume: Number(
      rawNode?.config?.volume
      ?? rawNode?.config?.ttsVolume
      ?? 1
    ),
    pitch: Number(
      rawNode?.config?.pitch
      ?? rawNode?.config?.ttsPitch
      ?? 0
    ),
    ttsSpeed: 1,
    ttsTone: 0,
    ttsVolume: 1,
    ttsPitch: 0,
    ttsIntensity: 0,
    ttsTimbre: 0,
    emotion: '',
    ...(rawNode?.config || {})
  }
  if (type === 'music') clearLegacySpeechFields(config)
  const mergeResult = type === 'video' && Boolean(
    rawNode?.data?.mergeSkill
    || rawNode?.data?.nodeRole === 'composite_result'
    || rawNode?.data?.operation === 'video_merge'
    || rawNode?.inputs?.operation === 'video_merge'
  )
  if (mergeResult) {
    Object.assign(config, {
      model: '',
      resolution: '',
      generation_mode: '',
      generate_audio: false,
      duration: 0,
      frame_rate: 30
    })
  }
  const node = {
    ...rawNode,
    id: String(
      rawNode?.id
      || `node-${Date.now()}-${Math.random().toString(16).slice(2)}`
    ),
    type,
    name: String(
      rawNode?.name || definition.name
    ),
    x: Number(rawNode?.x || 0),
    y: Number(rawNode?.y || 0),
    inputPorts: mergeResult
      ? ['video_url']
      : normalizeCanvasPortIds(
          rawNode?.inputPorts ?? rawNode?.input_ports,
          definition.inputs
        ),
    outputPorts: mergeResult
      ? ['video_url']
      : normalizeCanvasPortIds(
          rawNode?.outputPorts ?? rawNode?.output_ports,
          definition.outputs
        ),
    inputs: persistedNodeInputs(rawNode),
    outputs: rawNode?.outputs || {},
    config,
    status: rawNode?.status || 'idle',
    outputUrl: nodeStableCanvasMediaUrl(rawNode || {}),
    outputText: rawNode?.outputText
      || rawNode?.output_text
      || '',
    taskId: rawNode?.taskId
      || rawNode?.task_id
      || rawNode?.outputs?.task_id
      || '',
    data: mergeResult
      ? {
          ...(rawNode?.data || {}),
          mergeSkill: true,
          nodeRole: 'composite_result',
          operation: 'video_merge',
          sourceNodeIds: rawNode?.data?.sourceNodeIds
            || rawNode?.data?.generatedFrom
            || rawNode?.inputs?.source_node_ids
            || []
        }
      : rawNode?.data
  } as CanvasNode
  repairStaleCanvasUploadState(node)
  repairInterruptedCanvasGenerationState(node)
  return node
})

// Local drafts written by the canvas page. Defaults intentionally differ from
// hydrateCanvasWorkflowNodes (cloud workflows); keep both formats readable.
export const hydrateCanvasDraftNodes = (
  rawNodes: Partial<CanvasNode>[],
  persistedNodeInputs: PersistedNodeInputs
): CanvasNode[] => (
  rawNodes.map((node: Partial<CanvasNode>) => {
    const type = node.type === 'text' && node.config?.output_mode === 'scene3d' ? 'scene3d' : normalizeCanvasNodeType(node.type, 'text')
    const definition = nodeDefinitions[type]
    return {
      ...node,
      type,
      name: node.name || definition.name,
      inputPorts: normalizeCanvasPortIds(
        node.inputPorts || (node as any).input_ports,
        definition.inputs
      ),
      outputPorts: normalizeCanvasPortIds(
        node.outputPorts || (node as any).output_ports,
        definition.outputs
      ),
      inputs: persistedNodeInputs(node),
      outputs: node.outputs || {},
      config: {
        ...(type === 'scene3d' ? { output_mode: 'scene3d', scene3d_mode: 'make', max_tokens: 32768, reasoning_effort: 'high' } : {}),
        model: '',
        ratio: '16:9',
        resolution: type === 'video' ? '720p' : type === 'image' ? '2k' : '',
        imageEditMode: 'generate',
        generation_mode: 'omni_reference',
        generation_mode_manual: true,
        ark_portrait_mode: 'none',
        ark_virtual_human_asset_ids: [],
        generate_audio: type === 'video',
        duration: 5,
        frame_rate: 24,
        voice: '中文女声', speaker: defaultSystemSpeaker, voice_prompt: '', ...(type === 'music' ? { output_format: 'mp3' } : {}),
        sample_rate: 24000, bit_rate: 64000,
        speed: Number(node.config?.speed ?? node.config?.ttsSpeed ?? 1),
        volume: Number(node.config?.volume ?? node.config?.ttsVolume ?? 1),
        pitch: Number(node.config?.pitch ?? node.config?.ttsPitch ?? 0),
        ttsSpeed: 1, ttsTone: 0, ttsVolume: 1, ttsPitch: 0, ttsIntensity: 0, ttsTimbre: 0, emotion: '',
        ...(node.config || {})
      },
      status: node.status || 'idle',
      x: Number(node.x || 0),
      y: Number(node.y || 0),
    } as CanvasNode
  }).map((node: CanvasNode) => {
    repairStaleCanvasUploadState(node)
    repairInterruptedCanvasGenerationState(node)
    if (node.type === 'music') clearLegacySpeechFields(node.config)
    if (node.type === 'music' && node.name === nodeDefinitions.music.name && node.data?.fileName) {
      node.name = safeMentionLabel(node.data.fileName)
    }
    return node
  })
)
