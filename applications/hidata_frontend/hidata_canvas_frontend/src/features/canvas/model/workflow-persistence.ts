import type {
  CanvasNode
} from '../../../entities/canvas/model/types'
import type {
  SourceCanvasNodeRequest as CanvasNodeRequest
} from '@hidata/frontend-sdk/api'

// Old drafts hydrate every image with video and speech settings. Remove
// only the exact unrelated defaults, keeping overrides and model fields.
const imageDefaults: Record<string, unknown> = {
  generation_mode: 'omni_reference', generation_mode_manual: true,
  generate_audio: false, duration: 5, frame_rate: 24,
  voice: '中文女声', sample_rate: 24000, bit_rate: 64000,
  ttsSpeed: 1, ttsTone: 0, ttsVolume: 1, ttsPitch: 0, ttsIntensity: 0, ttsTimbre: 0
}

type CanvasNodeLike = Partial<CanvasNode> | Record<string, any>
type PromptNormalizer = (value: unknown) => string

const INTERNAL_MEDIA_URL_PREFIXES = [
  '/api/upload/content/',
  '/api/upload/image-content',
  '/api/upload/media-content',
  'asset://'
]

export const persistableCanvasOutputUrl = (
  value: unknown
) => {
  if (typeof value !== 'string') return ''
  const normalized = value.trim()
  if (!normalized) return ''
  if (/^https?:\/\//i.test(normalized)) return normalized
  return INTERNAL_MEDIA_URL_PREFIXES.some(
    (prefix) => normalized.startsWith(prefix)
  ) ? normalized : ''
}

export const createCanvasPersistence = (
  normalizePrompt: PromptNormalizer
) => {
  const shouldDropPersistedUrl = (value: unknown) => {
    if (typeof value !== 'string') return false
    return value.startsWith('blob:')
      || (
        value.startsWith('data:')
        && value.length > 180_000
      )
  }

  const compactPersistedValue = (value: any): any => {
    if (shouldDropPersistedUrl(value)) return ''
    if (Array.isArray(value)) {
      return value
        .map(compactPersistedValue)
        // Coordinates and boolean tracks are positional data: zero/false are
        // meaningful values, not empty media references.
        .filter(item => item !== '' && item !== undefined && item !== null)
    }
    if (!value || typeof value !== 'object') return value
    const next: Record<string, any> = {}
    Object.entries(value).forEach(([key, item]) => {
      if (key === 'raw') return
      const compacted = compactPersistedValue(item)
      if (compacted !== '' && compacted !== undefined) {
        next[key] = compacted
      }
    })
    return next
  }

  const persistedNodePrompt = (node: CanvasNodeLike) => {
    const inputs = (
      node?.inputs
      && typeof node.inputs === 'object'
      && !Array.isArray(node.inputs)
    ) ? node.inputs : {}
    const outputs = (
      node?.outputs
      && typeof node.outputs === 'object'
      && !Array.isArray(node.outputs)
    ) ? node.outputs : {}
    const data = (
      node?.data
      && typeof node.data === 'object'
      && !Array.isArray(node.data)
    ) ? node.data : {}
    const fallback = inputs.prompt
      || (node as any)?.prompt
      || node?.outputText
      || (node as any)?.output_text
      || outputs.prompt_desc
      || ''
    return normalizePrompt(
      data.promptDraft !== undefined
        ? data.promptDraft
        : fallback
    )
  }

  const persistedNodeInputs = (node: CanvasNodeLike) => {
    const inputs = (
      node?.inputs
      && typeof node.inputs === 'object'
      && !Array.isArray(node.inputs)
    ) ? { ...node.inputs } : {}
    const prompt = persistedNodePrompt(node)
    if (inputs.prompt !== prompt) inputs.prompt = prompt
    return inputs
  }

  const persistableNode = (node: CanvasNode): CanvasNodeRequest => {
    const data = compactPersistedValue(node.data || {})
    const outputs = compactPersistedValue(node.outputs || {})
    const inputs = compactPersistedValue(
      persistedNodeInputs(node)
    )
    const config = compactPersistedValue(node.config || {})
    // Empty settings explicitly disable unsupported model parameters. Dropping
    // them lets hydration restore defaults (for example Nano Banana's 2k),
    // which falsely changes the submission intent during its save preflight.
    for (const [key, value] of Object.entries(node.config || {})) {
      if (value === '' && key !== 'raw') config[key] = ''
    }
    if (node.type === 'image') {
      for (const key of Object.keys(imageDefaults)) {
        if (config[key] === imageDefaults[key]) delete config[key]
      }
      // The draft reader falls back to legacy TTS controls when the
      // corresponding modern field is absent. Preserve explicit overrides.
      if (config.speed === 1 && config.ttsSpeed == null) delete config.speed
      if (config.volume === 1 && config.ttsVolume == null) delete config.volume
      if (config.pitch === 0 && config.ttsPitch == null) delete config.pitch
      if (Array.isArray(config.ark_virtual_human_asset_ids) && !config.ark_virtual_human_asset_ids.length) {
        delete config.ark_virtual_human_asset_ids
      }
      if (config.ark_portrait_mode === 'none' && !config.ark_virtual_human_asset_ids) delete config.ark_portrait_mode
    }
    const outputUrl = persistableCanvasOutputUrl(
      shouldDropPersistedUrl(node.outputUrl)
        ? String(
          outputs.image_url
          || outputs.video_url
          || outputs.audio_url
          || outputs.cdn
          || outputs.output
          || data.src
          || ''
        )
        : node.outputUrl
    )
    // The live upload keeps its blob preview across saves. Match hydration's
    // empty fields and key order without mutating the upload or hiding edits.
    const pending = Boolean(data.uploadPending)
    const ordered = (value: Record<string, any>) => pending
      ? Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]]))
      : value
    return {
      id: node.id,
      type: node.type,
      name: node.name,
      x: node.x,
      y: node.y,
      inputPorts: [...node.inputPorts],
      outputPorts: [...node.outputPorts],
      status: node.status,
      error: node.error,
      outputUrl,
      outputText: pending ? node.outputText ?? '' : node.outputText,
      taskId: pending ? node.taskId ?? '' : node.taskId,
      config: ordered(config),
      data: ordered(data),
      outputs: ordered(outputs),
      inputs: ordered(inputs)
    }
  }

  return {
    shouldDropPersistedUrl,
    compactPersistedValue,
    persistedNodePrompt,
    persistedNodeInputs,
    persistableNode
  }
}
