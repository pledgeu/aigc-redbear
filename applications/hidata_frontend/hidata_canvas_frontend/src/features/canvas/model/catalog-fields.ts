import { isHubModel } from '../../../shared/lib/hub-model.ts'
import type { CatalogField, EnabledModel } from '../../../entities/generation-model/model/catalog.ts'

// RedBear Hub audio parameters are kept in config.params. Legacy editor defaults
// must not overwrite the selected voice or format when a draft is restored.
export function clearLegacySpeechFields(config: Record<string, unknown>) {
  if (!isHubModel(config.model)) return
  for (const key of ['speaker', 'voice', 'voice_prompt', 'emotion', 'sample_rate', 'bit_rate',
    'speed', 'volume', 'pitch', 'output_format', 'ttsSpeed', 'ttsVolume', 'ttsPitch',
    'duration', 'music_mode', 'lyrics', 'music_style', 'music_title', 'vocal_gender']) delete config[key]
}

export type CatalogInput = CatalogField & {
  key: string
  required: boolean
  value?: string | number | boolean
}

// The normal media controls already cover ratio, duration, resolution and quality.
// Only expose scalar inputs. File roles and protocol fields are server-managed.
const audioFields = new Set([
  'voice', 'response_format', 'instructions', 'speed', 'emotion', 'emotion_scale',
  'pitch', 'version', 'quality', 'tier', 'mode', 'vocal_gender', 'lyrics', 'title',
  'style', 'sample_rate', 'bitrate', 'sound_effects', 'duration',
])
const fieldLabels: Record<string, string> = {
  max_tokens: '输出长度上限 (tokens)', reasoning_effort: '思考深度', duration: '时长（秒）',
}
const builtIn = new Set(['ratio', 'aspect_ratio', 'size', 'resolution', 'duration', 'generate_audio'])

export function catalogFields(model: EnabledModel | undefined, params: Record<string, unknown> = {}): CatalogInput[] {
  const caps = model?.capabilities
  if (!model || !caps?.parameter_schema) return []
  const required = new Set(caps.required_parameters)
  return Object.entries(caps.parameter_schema).flatMap(([key, field]) => {
    if (!['number', 'integer', 'string', 'boolean'].includes(field.type)) return []
    const audio = model.model_type === 'audio' && audioFields.has(key)
    const text = model.model_type === 'text' && (key === 'max_tokens' || key === 'reasoning_effort')
    if ((!audio && builtIn.has(key)) || (key === 'quality' && model.model_type === 'image')) return []
    if (!required.has(key) && !audio && !text) return []
    const value = params[key] ?? model.default_params?.[key] ?? field.default
    return [{
      ...field, key, title: field.title || fieldLabels[key], required: required.has(key),
      value: typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
        ? value : undefined,
    }]
  })
}

export function catalogFieldIssue(fields: CatalogInput[]): string {
  for (const field of fields) {
    const label = field.title || field.key
    if (field.value == null || String(field.value).trim() === '') {
      if (field.required) return `请填写${label}`
      continue
    }
    if (field.enum?.length && !field.enum.includes(field.value)) return `请重新选择${label}`
    if (field.type === 'number' || field.type === 'integer') {
      const value = Number(field.value)
      if (!Number.isFinite(value) || (field.type === 'integer' && !Number.isInteger(value))
        || value < (field.minimum ?? -Infinity) || value > (field.maximum ?? Infinity)) {
        return `${label}超出可用范围`
      }
    }
  }
  return ''
}

export function updateCatalogField(params: Record<string, unknown> | undefined, field: CatalogInput, raw: string) {
  const next = { ...params }
  if (raw === '') delete next[field.key]
  else if (field.type === 'integer' || field.type === 'number') next[field.key] = Number(raw)
  else if (field.type === 'boolean') next[field.key] = raw === 'true'
  else next[field.key] = raw
  return next
}
