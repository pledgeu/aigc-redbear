import { clearLegacySpeechFields } from './catalog-fields.ts'
import type { Ref } from 'vue'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import type { EnabledModel } from '../../../entities/generation-model/model/catalog.ts'
import { modelCodeForUiValue } from '../../../entities/generation-model/model/catalog.ts'
import { defaultClonedSpeaker, defaultSystemSpeaker } from './generation-catalog.ts'

export const createCanvasAudioModelConfig = (enabledModels: Readonly<Ref<EnabledModel[]>>) => {
  const getAudioCatalogModel = (nodeOrModel: CanvasNode | string) => {
    const value = typeof nodeOrModel === 'string'
      ? nodeOrModel
      : String(nodeOrModel.config.model || '')
    const code = modelCodeForUiValue(value)
    return enabledModels.value.find((model) => model.model_type === 'audio' && model.code === code)
  }

  const getAudioSupportedParameters = (node: CanvasNode) => {
    const parameters = getAudioCatalogModel(node)?.capabilities?.parameters
    return Array.isArray(parameters)
      ? parameters
      : []
  }

  const supportsAudioParameter = (node: CanvasNode, parameter: string) => (
    node.type === 'music' && getAudioSupportedParameters(node).includes(parameter)
  )

  const supportsAnyAudioParameter = (node: CanvasNode, parameters: string[]) => (
    parameters.some((parameter) => supportsAudioParameter(node, parameter))
  )

  const isClonedAudioModel = (node: CanvasNode) => (
    getAudioCatalogModel(node)?.capabilities?.speaker_type === 'cloned'
    || modelCodeForUiValue(String(node.config.model || '')) === 'doubao-seed-icl-2-0'
  )

  const getAudioModelParameterHint = (node: CanvasNode) => (
    modelCodeForUiValue(String(node.config.model || '')) === 'suno-music'
      ? '每次生成固定计费 · 不按返回首数加减费用'
      : isClonedAudioModel(node)
      ? '复刻音色 · 参数由当前模型提供'
      : '可选音频参数由当前模型提供'
  )

  const applyAudioModelConfig = (node: CanvasNode, reset = false) => {
    if (node.type !== 'music') return
    const model = getAudioCatalogModel(node)
    if (model?.capabilities?.parameter_schema) {
      if (reset) delete node.config.params
      clearLegacySpeechFields(node.config)
      return
    }
    const defaults = model?.default_params || {}
    if (modelCodeForUiValue(String(node.config.model || '')) === 'suno-music') {
      for (const field of ['speaker', 'voice_prompt', 'language', 'emotion', 'sample_rate', 'bit_rate', 'speed', 'volume', 'pitch', 'ttsSpeed', 'ttsVolume', 'ttsPitch', 'provider_options']) delete node.config[field]
      Object.assign(node.config, {
        music_mode: reset ? 'song' : (node.config.music_mode || 'song'),
        lyrics: reset ? '' : (node.config.lyrics || ''),
        music_style: reset ? '' : (node.config.music_style || ''),
        music_title: reset ? '' : (node.config.music_title || ''),
        vocal_gender: reset ? 'auto' : (node.config.vocal_gender || 'auto'),
        output_format: 'mp3'
      })
      return
    }
    for (const field of ['music_mode', 'lyrics', 'music_style', 'music_title', 'vocal_gender']) delete node.config[field]
    const cloned = isClonedAudioModel(node)
    const fallbackSpeaker = cloned ? defaultClonedSpeaker : defaultSystemSpeaker
    const next = {
      speaker: String(defaults.speaker || (reset ? '' : node.config.speaker) || fallbackSpeaker),
      voice: cloned ? '复刻音色' : '中文女声',
      voiceSource: cloned ? 'mine' : 'system',
      voice_prompt: String(defaults.voice_prompt || (reset ? '' : node.config.voice_prompt) || ''),
      output_format: String(defaults.output_format || (reset ? '' : node.config.output_format) || 'mp3'),
      sample_rate: Number(defaults.sample_rate || (reset ? 0 : node.config.sample_rate) || 24000),
      bit_rate: Number(defaults.bit_rate || (reset ? 0 : node.config.bit_rate) || 64000),
      speed: Number(defaults.speed ?? (reset ? 1 : node.config.speed ?? node.config.ttsSpeed ?? 1)),
      volume: Number(defaults.volume ?? (reset ? 1 : node.config.volume ?? node.config.ttsVolume ?? 1)),
      pitch: Number(defaults.pitch ?? (reset ? 0 : node.config.pitch ?? node.config.ttsPitch ?? 0)),
      emotion: cloned ? '' : String(defaults.emotion ?? (reset ? '' : node.config.emotion || ''))
    }
    Object.assign(node.config, next, {
      // Keep older saved Canvas snapshots interoperable while the canonical
      // parameter names above are sent to the backend.
      ttsSpeed: next.speed,
      ttsVolume: next.volume,
      ttsPitch: next.pitch
    })
  }

  return {
    supportsAudioParameter,
    supportsAnyAudioParameter,
    isClonedAudioModel,
    getAudioModelParameterHint,
    applyAudioModelConfig
  }
}
