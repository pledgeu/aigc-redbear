import { isHubModel, isHubSeedance25 } from '../lib/hub-model.ts'
import { canvasConfiguredModelLabel, canvasHistoricalModelLabel, canvasPublicText, historicalCanvasModelCodes } from '../lib/canvas-model-display.ts'
import { hubModelLabel, modelDisplayLabel, modelParameterNotes } from '@hidata/frontend-sdk/model-display'
import { authFetch, getCachedUser } from './auth'

export type ModelCapabilities = {
  modes?: string[]
  resolutions?: string[] | null
  ratios?: string[] | null
  durations?: number[] | null
  output_formats?: string[]
  qualities?: string[] | null
  max_reference_images?: number
  max_reference_videos?: number
  max_reference_audios?: number
  max_reference_materials?: number | null
  min_input_video_duration_seconds?: number | null
  max_input_video_duration_seconds?: number | null
  max_reference_video_total_duration_seconds?: number | null
  min_input_video_pixel_count?: number | null
  parameters?: string[]
  speaker_type?: 'system' | 'cloned'
  usage_notes?: string[]
}

export type EnabledModel = {
  id: number
  code: string
  name: string
  is_hidden?: boolean
  model_type: 'text' | 'image' | 'video' | 'audio'
  input_types: string[]
  output_types: string[]
  default_params: Record<string, unknown>
  pricing_config: Record<string, unknown>
  capabilities: ModelCapabilities
  provider?: {
    id: number
    code: string
    name: string
    provider_type?: string
  } | null
}

export type GenerationPricingPolicy = {
  version: number
  enabled: boolean
  point_value_cny: string | number
  target_margin_rate: string | number
  usd_cny_rate: string | number
  minimum_charge_points: number
  rounding_mode: 'ceiling'
  settlement_overage_policy: string
}

let activeGenerationPricingPolicy: GenerationPricingPolicy | null = null

export const getActiveGenerationPricingPolicy = () => (
  activeGenerationPricingPolicy
)

// Keep legacy provider models executable for saved workflows, but do not
// offer them for new user selections. Bailian's Kling models use the distinct
// kling-v3 / kling-v3-omni codes and remain visible.
// The backend returns the selected Seedance2.0 route (Volcengine or RayiX).
// Both runtime codes must stay visible here; picker aliases merge them into
// the single Seedance2.0 entry while preserving the route's capabilities/pricing.
export const HIDDEN_MODEL_CODES = new Set([
  'moma-seedance-2-0',
  'oasis-seedance-2-0',
  'kling-image-3-0',
  'kling-3-0',
  // HappyHorse 1.1 is presented as one capability-aware family entry.
  // HappyHorse 1.0 is retained only for its dedicated video editor.
  'happyhorse-1-0-t2v',
  'happyhorse-1-0-i2v',
  'happyhorse-1-0-r2v'
])

export const isModelVisible = (
  model: EnabledModel
) => (
  !model.is_hidden
  && !HIDDEN_MODEL_CODES.has(model.code)
  && (model.provider?.code !== 'keling' || model.code === 'kling-4-0')
  && !(model.model_type === 'video' && model.provider?.code === 'moma')
)

export const MODEL_CODE_BY_UI_VALUE: Record<string, string> = {
  'Doubao 2.1 Pro': 'doubao-seed-2-1-pro',
  'Kimi K3': 'kimi-k3',
  'Kimi K3.1 Pro': 'kimi-k3.1-pro',
  'GPT-6 Astra': 'gpt-6-astra',
  'RayiX MiniMax H3': 'rayix-minimax-h3',
  'Speech 2.8 HD': 'doubao-seed-tts-2-0',
  'Seed ICL 2.0': 'doubao-seed-icl-2-0',
  'Seedream5.0 Lite': 'doubao-seedream-5-0-lite',
  'Seedream5.0 Pro': 'doubao-seedream-5-0-pro',
  'Image2': 'gpt-image-2-text-to-image',
  'Image2 edit': 'gpt-image-2-image-edit',
  'Image2.6': 'gpt-image-2-6-text-to-image',
  'Image2.6 edit': 'gpt-image-2-6-image-edit',
  'Image2.5': 'gpt-image-2-5-text-to-image',
  'Image2.5 edit': 'gpt-image-2-5-image-edit',
  'GPT image 2': 'gpt-image-2-text-to-image',
  'GPT image 2 edit': 'gpt-image-2-image-edit',
  'GPT image 2.5': 'gpt-image-2-5-text-to-image',
  'GPT image 2.5 edit': 'gpt-image-2-5-image-edit',
  'Nano Banana': 'nano-banana-text-to-image',
  'Nano Banana edit': 'nano-banana-image-edit',
  'Nano Banana 2': 'nano-banana-2-text-to-image',
  'Nano Banana 2.1': 'nano-banana-2-1-text-to-image',
  'Nano Banana 2.1 edit': 'nano-banana-2-1-image-edit',
  'Midjourney': 'midjourney-text-to-image',
  'Midjourney 风格参考': 'midjourney-image-edit',
  'Muse Image': 'muse-image-text-to-image',
  'Muse Image edit': 'muse-image-image-edit',
  'Nano Banana 2 edit': 'nano-banana-2-image-edit',
  'Nano Banana pro': 'nano-banana-pro-text-to-image',
  'Nano Banana pro edit': 'nano-banana-pro-image-edit',
  'Grok 2 Image': 'grok-2-image',
  'Grok Image': 'grok-image',
  'Grok Image Quality': 'grok-image-quality',
  'Grok Image（WaveSpeed）': 'ws-grok-image',
  'Grok Image Quality（WaveSpeed）': 'ws-grok-image-quality',
  'Grok Video（WaveSpeed）': 'ws-grok-video',
  'Kling Image 3.0': 'kling-image-3-0',
  'Seedance2.0': 'doubao-seedance-2-0',
  'Seedance2.0 fast': 'doubao-seedance-2-0-fast',
  'Seedance2.0 mini': 'doubao-seedance-2-0-mini',
  'Seedance2.5': 'doubao-seedance-2-5',
  'seedance2.5': 'xiaojuzi-seedance-2-5-full',
  'SD2.5': 'xiaojuzi-seedance-2-5-c3',
  'seedance2-5': 'xiaojuzi-seedance-2-5-c3',
  'seedance2-5-全参': 'xiaojuzi-seedance-2-5-full',
  '移动云 Seedance2.0': 'moma-seedance-2-0',
  'RayiX Seedance2.0': 'rayix-seedance-2-0',
  'RayiX Seedance 2.0': 'rayix-seedance-2-0',
  'Oasis Seedance2.0': 'oasis-seedance-2-0',
  'Kling 3.0': 'kling-3-0',
  'Kling 4.0': 'kling-4-0',
  '可灵 4.0': 'kling-4-0',
  '百炼 Kling V3': 'kling-v3',
  '百炼 Kling V3 Omni': 'kling-v3-omni',
  'Wan 3.0': 'wan3-0-video',
  'wan3.0-video': 'wan3-0-video',
  'Wan 2.2 Animate Mix': 'wan2-2-animate-mix',
  'Grok Video': 'grok-video',
  'MiniMax H3': 'minimax-h3',
  'HappyHorse 1.1': 'happyhorse-1-1-t2v',
  'HappyHorse 1.1 T2V': 'happyhorse-1-1-t2v',
  'HappyHorse 1.1 I2V': 'happyhorse-1-1-i2v',
  'HappyHorse 1.1 R2V': 'happyhorse-1-1-r2v',
  'HappyHorse 1.0': 'happyhorse-1-0-t2v',
  'HappyHorse T2V': 'happyhorse-1-0-t2v',
  'HappyHorse I2V': 'happyhorse-1-0-i2v',
  'HappyHorse R2V': 'happyhorse-1-0-r2v',
  'HappyHorse Video Edit': 'happyhorse-1-0-video-edit'
}

const MODEL_PICKER_VALUE_BY_UI_VALUE: Record<string, string> = {
  'token6688-stable-seedance-2-0': 'Seedance2.0',
  'token6688-stable-seedance-2-0-fast': 'Seedance2.0 fast',
  'token6688-stable-seedance-2-0-mini': 'Seedance2.0 mini',
  'xiaojuzi-seedance-2-5-c3': 'SD2.5',
  'jinchuan-seedance-2-5': 'seedance2.5',
  'xiaojuzi-seedance-2-5-full': 'seedance2.5',
  'jinchuan-seedance-2-0': 'Seedance2.0',
  'jinchuan-seedance-2-0-fast': 'Seedance2.0 fast',
  'jinchuan-seedance-2-0-mini': 'Seedance2.0 mini',
  'jinchuan-minimax-h3': 'MiniMax H3',
  'jinchuan-wan-3-0': 'Wan 3.0',
  'wan3-0-video': 'Wan 3.0',
  'jinchuan-kling-4': 'Kling 4.0',
  'kling-4-0': 'Kling 4.0',

  'ws-grok-image': 'Grok Image（WaveSpeed）',
  'ws-grok-image-quality': 'Grok Image Quality（WaveSpeed）',
  'ws-grok-video': 'Grok Video（WaveSpeed）',
  'minimax-h3': 'MiniMax H3',
  'osprey-minimax-h3': 'MiniMax H3',
  'rayix-minimax-h3': 'MiniMax H3',
  'RayiX MiniMax H3': 'MiniMax H3',
  'azure-gpt-image-2-text-to-image': 'Image2',
  'azure-gpt-image-2-image-edit': 'Image2',
  'azure-gpt-image-2-5-text-to-image': 'Image2.5',
  'azure-gpt-image-2-5-image-edit': 'Image2.5',
  'Image2 edit': 'Image2',
  'Image2.6 edit': 'Image2.6',
  'Image2.5 edit': 'Image2.5',
  'GPT image 2': 'Image2',
  'GPT image 2 edit': 'Image2',
  'GPT image 2.5': 'Image2.5',
  'GPT image 2.5 edit': 'Image2.5',
  'Nano Banana edit': 'Nano Banana',
  'Nano Banana 2 edit': 'Nano Banana 2',
  'Nano Banana 2.1 edit': 'Nano Banana 2.1',
  'Midjourney 风格参考': 'Midjourney',
  'Muse Image edit': 'Muse Image',
  'Nano Banana pro edit': 'Nano Banana pro',
  'doubao-seedance-2-0': 'Seedance2.0',
  'doubao-seedance-2-0-fast': 'Seedance2.0 fast',
  'doubao-seedance-2-0-mini': 'Seedance2.0 mini',
  'rayix-seedance-2-0': 'Seedance2.0',
  'oasis-seedance-2-0': 'Seedance2.0',
  'moma-seedance-2-0': 'Seedance2.0',
  'RayiX Seedance2.0': 'Seedance2.0',
  'RayiX Seedance 2.0': 'Seedance2.0',
  'Oasis Seedance2.0': 'Seedance2.0',
  '移动云 Seedance2.0': 'Seedance2.0',
  'HappyHorse 1.1 T2V': 'HappyHorse 1.1',
  'HappyHorse 1.1 I2V': 'HappyHorse 1.1',
  'HappyHorse 1.1 R2V': 'HappyHorse 1.1',
  'HappyHorse T2V': 'HappyHorse 1.0',
  'HappyHorse I2V': 'HappyHorse 1.0',
  'HappyHorse R2V': 'HappyHorse 1.0'
}

const FIXED_MODEL_DISPLAY_NAMES: Record<string, string> = {
  'HappyHorse Video Edit': 'HappyHorse 1.0 视频编辑'
}

const inferImageFamilyPickerValue = (value: string) => {
  const normalized = value
    .trim()
    .toLowerCase()
    .replace(/[_-]+/g, ' ')
    .replace(/^azure (?:openai )?/, '')
    .replace(/\s+/g, ' ')
  const version = /^(?:gpt )?image ?2[ .]([56])(?: text to image| image edit| edit)?$/.exec(normalized)
  if (version) return `Image2.${version[1]}`
  if (/^(?:gpt )?image ?2(?: text to image| image edit| edit)?$/.test(normalized)) {
    return 'Image2'
  }
  if (/^nano banana 2[ .]1(?: text to image| image edit| edit)?$/.test(normalized)) return 'Nano Banana 2.1'
  if (/^midjourney(?: text to image| image edit| 风格参考)?$/.test(normalized)) return 'Midjourney'
  if (/^muse image(?: text to image| image edit| edit)?$/.test(normalized)) return 'Muse Image'
  if (/^nano banana 2(?: text to image| image edit| edit)?$/.test(normalized)) {
    return 'Nano Banana 2'
  }
  if (/^nano banana pro(?: text to image| image edit| edit)?$/.test(normalized)) {
    return 'Nano Banana pro'
  }
  if (/^nano banana(?: text to image| image edit| edit)?$/.test(normalized)) {
    return 'Nano Banana'
  }
  return ''
}

export const modelPickerValueForUiValue = (value: string) => (
  MODEL_PICKER_VALUE_BY_UI_VALUE[value]
  || MODEL_PICKER_VALUE_BY_UI_VALUE[MODEL_CODE_BY_UI_VALUE[value] || '']
  || inferImageFamilyPickerValue(value)
  || value
)

export const uniqueModelPickerValues = (
  values: string[],
  _models: EnabledModel[] = []
) => {
  const seenFamilies = new Set<string>()
  const uniqueValues = values.reduce<string[]>((result, value) => {
    const pickerValue = modelPickerValueForUiValue(value)
    if (seenFamilies.has(pickerValue)) return result
    seenFamilies.add(pickerValue)
    result.push(MODEL_CODE_BY_UI_VALUE[pickerValue] ? pickerValue : value)
    return result
  }, [])
  return uniqueValues
}

export const modelCodeForUiValue = (value: string) => (
  MODEL_CODE_BY_UI_VALUE[value] || value
)

export const modelByUiValue = (
  models: EnabledModel[],
  value: string
) => {
  const code = modelCodeForUiValue(value)
  return models.find((model) => model.code === code)
    || models.find((model) => (
      modelPickerValueForUiValue(model.code)
      === modelPickerValueForUiValue(value)
    ))
}

export const modelDisplayName = (
  models: EnabledModel[],
  value: string
) => {
  if (!value.trim() || value === '—') return value
  const legacyValue = value.replace(/^(?:Hi\s+)+/, '')
  const displayValue = historicalCanvasModelCodes[legacyValue] || legacyValue
  const configuredName = modelByUiValue(models, displayValue)?.name
  if (isHubModel(displayValue) && !isHubSeedance25(displayValue) && configuredName?.trim()) return hubModelLabel(configuredName.trim())
  if (configuredName?.trim()) return canvasConfiguredModelLabel(configuredName)
  const historicalLabel = canvasHistoricalModelLabel(legacyValue)
  if (historicalLabel) return historicalLabel
  const pickerValue = modelPickerValueForUiValue(value)
  return canvasConfiguredModelLabel(modelDisplayLabel(FIXED_MODEL_DISPLAY_NAMES[pickerValue] || pickerValue))
}

export const modelCapabilities = (
  models: EnabledModel[],
  value: string
) => modelByUiValue(models, value)?.capabilities || {}

export type ModelPickerMetadata = {
  badges: string[]
  notes: string[]
}

const normalizeResolutionLabel = (value: string) => (
  value.replace(/k\b/gi, 'K').replace(/p\b/gi, 'P')
)

const formatResolutionBadge = (values?: string[] | null) => {
  const resolutions = Array.from(
    new Set((values || []).map(normalizeResolutionLabel))
  )
  if (!resolutions.length) return ''
  if (resolutions.length === 1) return resolutions[0]
  if (resolutions.length <= 3) return resolutions.join('/')
  return `${resolutions[0]}–${resolutions[resolutions.length - 1]}`
}

const formatDurationBadge = (values?: number[] | null) => {
  const durations = Array.from(
    new Set((values || []).filter(Number.isFinite))
  ).sort((left, right) => left - right)
  if (!durations.length) return ''
  if (durations.length === 1) return `${durations[0]}秒`
  if (durations.length <= 3) return `${durations.join('/')}秒`
  return `${durations[0]}–${durations[durations.length - 1]}秒`
}

const modelCandidatesForUiValue = (
  models: EnabledModel[],
  value: string
) => {
  const direct = modelByUiValue(models, value)
  if (direct) return [direct]
  const pickerValue = modelPickerValueForUiValue(value)
  return models.filter((model) => (
    Object.entries(MODEL_CODE_BY_UI_VALUE).some(([label, code]) => (
      code === model.code
      && modelPickerValueForUiValue(label) === pickerValue
    ))
  ))
}

export const modelPickerMetadata = (
  models: EnabledModel[],
  value: string,
  fallbackCapabilities: ModelCapabilities = {}
): ModelPickerMetadata => {
  const candidates = modelCandidatesForUiValue(models, value)
  const capabilities = {
    ...fallbackCapabilities,
    ...(candidates[0]?.capabilities || {})
  }
  const isVideoModel = (
    candidates[0]?.model_type === 'video'
    || fallbackCapabilities.durations !== undefined
  )
  const badges = [
    formatResolutionBadge(capabilities.resolutions),
    capabilities.durations === null && isVideoModel
      ? '时长跟随素材'
      : formatDurationBadge(capabilities.durations),
    capabilities.parameters?.includes('generate_audio') ? '可生成音频' : ''
  ].filter(Boolean)
  const notes = [
    ...(Array.isArray(capabilities.usage_notes)
      ? capabilities.usage_notes
      : []),
    ...candidates.flatMap((model) => (
      Array.isArray(model.capabilities.usage_notes)
        ? model.capabilities.usage_notes
        : []
    ))
  ]
  const modes = capabilities.modes || []
  if (
    modes.length === 1
    && (modes[0] === 'video_to_video' || modes[0] === 'video_edit')
  ) {
    notes.push('需要输入视频素材')
  }
  if (modes.length === 1 && modes[0] === 'image_edit') {
    notes.push('需要至少1张参考图')
  }
  if (
    Number.isFinite(capabilities.min_input_video_duration_seconds)
  ) {
    notes.push(
      `输入视频不少于${capabilities.min_input_video_duration_seconds}秒`
    )
  }
  if (
    Number.isFinite(capabilities.max_input_video_duration_seconds)
  ) {
    notes.push(
      `输入视频不超过${capabilities.max_input_video_duration_seconds}秒`
    )
  }
  if (capabilities.speaker_type === 'cloned') {
    notes.push('需要已复刻的音色')
  }
  return {
    badges: Array.from(new Set(badges)),
    notes: modelParameterNotes(notes).map(canvasPublicText).filter(Boolean)
  }
}

export const filterModelParameters = (
  models: EnabledModel[],
  value: string,
  parameters: Record<string, any>
) => {
  const capabilities = modelCapabilities(models, value)
  if (!Array.isArray(capabilities.parameters)) {
    return Object.fromEntries(
      Object.entries(parameters).filter(([, fieldValue]) => (
        fieldValue !== undefined
        && fieldValue !== null
        && fieldValue !== ''
      ))
    )
  }
  const supported = new Set(capabilities.parameters || [])
  const capabilityFields = new Set([
    'size',
    'quality',
    'ratio',
    'resolution',
    'duration',
    'generate_audio'
  ])
  const optionFields: Record<string, keyof ModelCapabilities> = {
    size: 'resolutions',
    resolution: 'resolutions',
    quality: 'qualities',
    ratio: 'ratios',
    duration: 'durations'
  }

  return Object.fromEntries(
    Object.entries(parameters).filter(([key, fieldValue]) => {
      if (fieldValue === undefined || fieldValue === null || fieldValue === '') return false
      if (capabilityFields.has(key) && !supported.has(key)) return false
      const optionField = optionFields[key]
      const options = optionField ? capabilities[optionField] : undefined
      return (
        !Array.isArray(options)
        || (options as any[]).includes(fieldValue)
      )
    })
  )
}

const MODEL_CATALOG_TTL_MS = 60_000
let modelCatalogCache: { userId: number; savedAt: number; models: EnabledModel[]; policy: GenerationPricingPolicy | null } | null = null
let modelCatalogRequest: { userId: number; promise: Promise<EnabledModel[]> } | null = null

export const fetchEnabledModels = (options: { force?: boolean } = {}): Promise<EnabledModel[]> => {
  const userId = Number(getCachedUser()?.id || 0)
  if (!options.force && modelCatalogCache?.userId === userId && Date.now() - modelCatalogCache.savedAt < MODEL_CATALOG_TTL_MS) {
    activeGenerationPricingPolicy = modelCatalogCache.policy
    return Promise.resolve(modelCatalogCache.models)
  }
  if (modelCatalogRequest?.userId === userId) return modelCatalogRequest.promise
  const request = { userId, promise: loadEnabledModels(userId) }
  modelCatalogRequest = request
  void request.promise.finally(() => {
    if (modelCatalogRequest === request) modelCatalogRequest = null
  }).catch(() => { /* Callers handle errors; a failed fetch is never cached. */ })
  return request.promise
}

const loadEnabledModels = async (userId: number): Promise<EnabledModel[]> => {
  let policy = modelCatalogCache?.userId === userId ? modelCatalogCache.policy : null
  // Preserve estimates in other tools without holding the model picker on this request.
  void authFetch('/api/generation/pricing-policy').then(async response => {
    const body = await response.json().catch(() => ({}))
    if (!response.ok || !body?.data || userId !== Number(getCachedUser()?.id || 0)) return
    policy = body.data as GenerationPricingPolicy
    activeGenerationPricingPolicy = policy
    if (modelCatalogCache?.userId === userId) modelCatalogCache.policy = policy
  }).catch(() => undefined)
  const items: EnabledModel[] = []
  let offset = 0
  while (true) {
    const response = await authFetch(`/api/ai/models?offset=${offset}&limit=100`)
    const body = await response.json().catch(() => ({}))
    if (!response.ok || !Array.isArray(body?.items)) throw new Error(body?.message || '模型目录加载失败')
    items.push(...body.items)
    offset += body.items.length
    if (!body.items.length && offset < Number(body.total)) throw new Error('模型目录加载不完整，请重试')
    if (!body.items.length || offset >= Number(body.total ?? offset)) break
  }
  // Pricing is advisory here. Server quotes validate the current retail price.
  const models = [...new Map(items.filter(isModelVisible).map(model => [model.code, model])).values()]
  // An old account's in-flight response must not replace the active catalog.
  if (userId === Number(getCachedUser()?.id || 0)) {
    activeGenerationPricingPolicy = policy
    modelCatalogCache = { userId, savedAt: Date.now(), models, policy }
  }
  return models
}
