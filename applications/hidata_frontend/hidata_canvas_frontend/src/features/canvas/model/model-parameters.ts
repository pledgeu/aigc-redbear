import { isHubModel } from '../../../shared/lib/hub-model.ts'
import type { Ref } from 'vue'
import { imageResolutionChoices } from '@hidata/frontend-sdk/image-parameters'
import { videoParameterChoices, normalizeVideoProviderOptions, type VideoParameterRules } from '@hidata/frontend-sdk/video-parameters'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import type { EnabledModel } from '../../../entities/generation-model/model/catalog.ts'
import { modelCapabilities, modelCodeForUiValue, modelByUiValue } from '../../../entities/generation-model/model/catalog.ts'
import { imageQualities, imageRatios, videoRatios, videoDurations, videoResolutions, videoModelCapabilities } from './generation-catalog.ts'

// Keep 4K hidden, including stale catalogs that advertised it for Seedream Pro.
const visibleCanvasResolutions = (
  options: readonly string[]
) => (
  options.filter((resolution) => String(resolution).trim().toLowerCase() !== '4k')
)

export const createCanvasModelParameters = (options: {
  enabledModels: Readonly<Ref<EnabledModel[]>>
  getVideoReferenceItems: (node: CanvasNode) => readonly unknown[]
  getEffectiveVideoInputUrls: (node: CanvasNode) => string[]
  getVideoEffectiveMode: (node: CanvasNode) => string
  normalizeReferences: (value: unknown) => string[]
  getEffectiveAudioInputUrls?: (node: CanvasNode) => string[]
  getReferenceMediaDurations?: (node: CanvasNode, media: 'video' | 'audio') => Array<number | undefined>
}) => {
  const { enabledModels, getVideoReferenceItems, getEffectiveVideoInputUrls, getVideoEffectiveMode, normalizeReferences } = options
  const resolveModelCode = (value: string) => modelByUiValue(enabledModels.value, value)?.code || modelCodeForUiValue(value)
  const selectedChannelChoices = (node: CanvasNode) => {
    if (node.type !== 'video') return undefined
    const caps = modelCapabilities(enabledModels.value, String(node.config.model || '')) as { video_parameter_rules?: VideoParameterRules }
    const mode = getVideoEffectiveMode(node)
    const sendsVideos = ['omni_reference','reference_to_video','video_edit','video_extend'].includes(mode)
    const sendsAudios = ['omni_reference','reference_to_video'].includes(mode)
    const referenceCount = getVideoReferenceItems(node).length
    const totalSeconds = (media: 'video' | 'audio') => {
      const values = options.getReferenceMediaDurations?.(node, media) || []
      return values.length && values.every(value => Number.isFinite(value) && Number(value) > 0)
        ? values.reduce<number>((total, value) => total + Number(value), 0) : undefined
    }
    return videoParameterChoices(caps.video_parameter_rules, { mode,
      videoSeconds: sendsVideos ? totalSeconds('video') : undefined, audioSeconds: sendsAudios ? totalSeconds('audio') : undefined,
      providerOptions: node.config.provider_options || node.inputs.provider_options,
      resolution: String(node.config.resolution || ''), duration: Number(node.config.duration), ratio: String(node.config.ratio || ''),
      images: mode === 'text_to_video' ? 0 : mode === 'first_frame' ? Math.min(1,referenceCount) : mode === 'first_last' ? Math.min(2,referenceCount) : referenceCount,
      videos: sendsVideos ? getEffectiveVideoInputUrls(node).length : 0,
      audios: sendsAudios ? (options.getEffectiveAudioInputUrls?.(node) ?? normalizeReferences(node.inputs.audio_urls || node.inputs.audio_url)).length : 0 })
  }
  const isMiniMaxH3Node = (node: CanvasNode) => (
    node.type === 'video'
    && ['minimax-h3', 'osprey-minimax-h3', 'rayix-minimax-h3', 'tencent-minimax-h3', 'tencent-minimax-h3-max'].includes(resolveModelCode(
      String(node.config.model || '')
    ))
  )

  const hasMiniMaxH3References = (node: CanvasNode) => (
    getVideoReferenceItems(node).length > 0
    || getEffectiveVideoInputUrls(node).length > 0
    || normalizeReferences(
      node.inputs.audio_urls || node.inputs.audio_url
    ).length > 0
  )

  type VideoParameterConstraint = {
    valueLabel: string
    reason: string
  }

  const getNodeVideoParameterConstraint = (
    node: CanvasNode,
    parameter: 'ratio' | 'duration'
  ): VideoParameterConstraint | null => {
    if (node.type !== 'video') return null
    const modelValue = String(node.config.model || '')
    const modelCode = resolveModelCode(modelValue)
    const capabilities = modelCapabilities(
      enabledModels.value,
      modelValue
    )
    const selectedRules = (capabilities as { video_parameter_rules?: VideoParameterRules }).video_parameter_rules
    if (parameter === 'duration' && selectedRules?.model === 'seedance-2-0-official'
      && getVideoEffectiveMode(node) === 'video_edit') {
      return { valueLabel: '跟随参考视频', reason: '编辑成片按参考视频总时长就近取 4–15 秒' }
    }
    const imageReferences = getVideoReferenceItems(node)
    const effectiveMode = getVideoEffectiveMode(node)
    if (parameter === 'ratio') {
      if (modelCode === 'token6688-mu-video' && effectiveMode === 'video_extend') {
        return { valueLabel: '跟随原视频', reason: '续写沿用源视频画幅，成片固定 20 秒' }
      }
      if (['token6688-viduq4', 'token6688-seedance-2-5-promo'].includes(modelCode) && effectiveMode === 'first_frame') {
        return { valueLabel: '跟随首帧图片', reason: '首帧模式由输入图片决定画面比例' }
      }
    }
    if (modelCode === 'ws-grok-video-edit' || (modelCode === 'ws-grok-video-extend' && parameter === 'ratio')) {
      return { valueLabel: '跟随原视频', reason: '输出沿用源视频规格' }
    }
    if (modelCode === 'doubao-seedance-2-5') {
      if (effectiveMode === 'video_edit') {
        return { valueLabel: '跟随原视频', reason: parameter === 'duration'
          ? '编辑模式保留原视频时长，待编辑视频须为 4–30 秒'
          : '编辑模式保留原视频比例' }
      }
      if (parameter === 'ratio' && ['video_extend', 'first_frame', 'first_last'].includes(effectiveMode)) {
        return { valueLabel: effectiveMode === 'video_extend' ? '跟随原视频' : '跟随首帧图片', reason: '当前模式自动沿用输入素材比例' }
      }
    }
    const hasFrameInput = (
      imageReferences.length > 0
      && (
        effectiveMode === 'first_frame'
        || effectiveMode === 'first_last'
      )
    )
    const providerOptions = (
      node.config.provider_options
      || node.inputs.provider_options
      || {}
    ) as Record<string, unknown>
    const isKlingOmniBaseVideo = (
      modelCode === 'kling-v3-omni'
      && getEffectiveVideoInputUrls(node).length > 0
      && providerOptions.video_type === 'base'
    )

    if (parameter === 'ratio') {
      if (
        hasFrameInput
        && (
          modelCode === 'kling-v3'
          || modelCode === 'kling-v3-omni'
          || modelCode === 'kling-4-0'
          || modelCode.startsWith('jinchuan-')
        )
      ) {
        return {
          valueLabel: '跟随首帧图片',
          reason: '当前首帧模式沿用输入图片比例，提交时不会传 ratio'
        }
      }
      if (
        modelCode === 'happyhorse-1-0-i2v'
        || modelCode === 'happyhorse-1-1-i2v'
      ) {
        return {
          valueLabel: '跟随首帧图片',
          reason: '该模型的首帧生视频比例由输入图片决定'
        }
      }
      if (
        modelCode === 'wan2-2-animate-mix'
        || isKlingOmniBaseVideo
      ) {
        return {
          valueLabel: '跟随输入视频',
          reason: '该模式沿用输入视频比例，提交时不会传 ratio'
        }
      }
      if (modelCode === 'happyhorse-1-0-video-edit') {
        return {
          valueLabel: '由模型自动决定',
          reason: '该视频编辑模型不接受比例参数'
        }
      }
      if (capabilities.ratios === null) {
        return {
          valueLabel: '由模型自动决定',
          reason: '该模型不接受比例参数'
        }
      }
      return null
    }

    if (
      modelCode === 'wan2-2-animate-mix'
      || isKlingOmniBaseVideo
    ) {
      return {
        valueLabel: '跟随输入视频',
        reason: '该模式沿用输入视频时长，提交时不会传 duration'
      }
    }
    if (modelCode === 'happyhorse-1-0-video-edit') {
      return {
        valueLabel: '跟随输入视频',
        reason: '输出时长由输入视频决定'
      }
    }
    if (capabilities.durations === null) {
      return {
        valueLabel: '由模型自动决定',
        reason: '该模型不接受时长参数'
      }
    }
    return null
  }

  const getNodeRatioOptions = (node: CanvasNode) => {
    if (getNodeVideoParameterConstraint(node, 'ratio')) return []
    const channelChoices = selectedChannelChoices(node)
    if (channelChoices) return channelChoices.ratios
    const options = modelCapabilities(
      enabledModels.value,
      String(node.config.model || '')
    ).ratios
    const resolvedOptions = options === null
      ? []
      : Array.isArray(options)
        ? options
        : node.type === 'video'
          ? videoRatios
          : imageRatios
    if (resolveModelCode(String(node.config.model || '')) === 'token6688-mu-video') {
      const mode = getVideoEffectiveMode(node)
      if (mode === 'director') return resolvedOptions.filter(ratio => ['16:9', '9:16', '1:1'].includes(ratio))
      if (Number(node.config.duration) !== 10 || !['text_to_video', 'omni_reference', 'reference_to_video'].includes(mode)) {
        return resolvedOptions.filter(ratio => !['3:2', '2:3'].includes(ratio))
      }
    }
    if (!isMiniMaxH3Node(node)) return resolvedOptions

    const concreteRatios = resolvedOptions.filter(
      (ratio) => ratio !== 'adaptive'
    )
    if (!hasMiniMaxH3References(node)) {
      // MiniMax H3 text-to-video requires an explicit concrete ratio.
      return concreteRatios
    }
    const mode = getVideoEffectiveMode(node)
    if (mode === 'first_frame' || mode === 'first_last') {
      // Image-to-video always derives its ratio from the frame image.
      return ['adaptive']
    }
    // Multimodal reference generation defaults to adaptive while still
    // allowing the user to explicitly select a concrete ratio.
    return ['adaptive', ...concreteRatios]
  }

  const ensureCompatibleNodeRatio = (
    node: CanvasNode,
    preferAdaptive = false
  ) => {
    if (node.type !== 'video' && node.type !== 'image') return
    const ratioOptions = getNodeRatioOptions(node)
    if (!ratioOptions.length) {
      node.config.ratio = ''
      return
    }
    if (
      isMiniMaxH3Node(node)
      && hasMiniMaxH3References(node)
      && (
        preferAdaptive
        || !node.data?.ratioOverride
        || ratioOptions.length === 1
      )
    ) {
      node.config.ratio = 'adaptive'
      return
    }
    if (!ratioOptions.includes(String(node.config.ratio || ''))) {
      node.config.ratio = (
        ratioOptions.includes('16:9')
          ? '16:9'
          : ratioOptions[0]
      ) || ''
    }
  }

  const getImageOutputFormats = (node: CanvasNode) => (
    modelCapabilities(enabledModels.value, String(node.config.model || '')).output_formats || []
  )

  const getNodeQualityOptions = (node: CanvasNode): string[] => {
    if (node.type !== 'image') return []
    const options = modelCapabilities(enabledModels.value, String(node.config.model || '')).qualities
    return Array.isArray(options) ? options : []
  }

  const getNodeResolutionOptions = (node: CanvasNode) => {
    if (node.type === 'video') {
      return getCompatibleVideoResolutions(node)
    }
    // Protect saved canvases even while a stale model catalog is cached.
    if (resolveModelCode(String(node.config.model || '')) === 'doubao-seedream-5-0-pro') {
      return ['1k', '2k']
    }
    const caps = modelCapabilities(enabledModels.value, String(node.config.model || ''))
    if (caps.sizes?.length) return imageResolutionChoices(caps)
    const options = caps.resolutions
    if (options === null) return []
    if (Array.isArray(options)) {
      if (isHubModel(resolveModelCode(String(node.config.model || '')))) return options
      return visibleCanvasResolutions(options)
    }
    if (node.type === 'image') {
      return visibleCanvasResolutions(imageQualities)
    }
    return []
  }

  const getNodeDurationOptions = (node: CanvasNode) => {
    if (getNodeVideoParameterConstraint(node, 'duration')) return []
    const channelChoices = selectedChannelChoices(node)
    if (channelChoices) return channelChoices.durations
    const options = modelCapabilities(
      enabledModels.value,
      String(node.config.model || '')
    ).durations
    if (options === null) return []
    const resolvedOptions = Array.isArray(options)
      ? options
      : videoDurations
    if (resolveModelCode(String(node.config.model || '')) === 'token6688-mu-video') {
      const mode = getVideoEffectiveMode(node)
      if (mode === 'video_extend') return [20]
      if (mode === 'director') return resolvedOptions.filter(duration => [10, 20, 30, 60].includes(duration))
      if (getVideoReferenceItems(node).length > 4) return [10]
    }
    if (
      resolveModelCode(
        String(node.config.model || '')
      ) === 'kling-v3-omni'
      && getEffectiveVideoInputUrls(node).length > 0
    ) {
      // Bailian's feature-video mode supports 3-10 seconds, while the same
      // model allows up to 15 seconds without an input video.
      return resolvedOptions.filter((duration) => duration <= 10)
    }
    return resolvedOptions
  }

  const ensureCompatibleNodeDuration = (node: CanvasNode) => {
    if (node.type !== 'video') return
    const durationOptions = getNodeDurationOptions(node)
    if (!durationOptions.length) {
      node.config.duration = null
      return
    }
    if (!durationOptions.includes(Number(node.config.duration))) {
      node.config.duration = durationOptions[0] ?? null
    }
  }

  const getCompatibleVideoResolutions = (node: CanvasNode) => {
    const channelChoices = selectedChannelChoices(node)
    if (channelChoices) return channelChoices.resolutions
    const model = String(node.config.model || '')
    const catalogOptions = modelCapabilities(
      enabledModels.value,
      model
    ).resolutions
    if (catalogOptions === null) return []
    const supported = Array.isArray(catalogOptions)
      ? catalogOptions
      : videoModelCapabilities[model]?.resolutions
    if (Array.isArray(supported) && !supported.length) return []
    const options = supported?.length ? supported : videoResolutions
    if (isHubModel(resolveModelCode(model)) && Array.isArray(catalogOptions)) return catalogOptions
    if (resolveModelCode(model).startsWith('token6688-') && Array.isArray(catalogOptions)) {
      if (resolveModelCode(model) === 'token6688-mu-video' && getVideoEffectiveMode(node) === 'video_extend') return []
      return catalogOptions
    }
    if (['jinchuan-seedance-2-0', 'xiaojuzi-seedance-2-5-stable'].includes(resolveModelCode(model))) return options
    return visibleCanvasResolutions(
      options
    )
  }

  const ensureCompatibleNodeResolution = (node: CanvasNode) => {
    if (node.type !== 'video' && node.type !== 'image') return
    if (node.type === 'video') {
      const caps = modelCapabilities(enabledModels.value, String(node.config.model || '')) as { video_parameter_rules?: VideoParameterRules }
      if (caps.video_parameter_rules) {
        for (const values of [node.inputs, node.config]) if (values.provider_options) {
          values.provider_options = normalizeVideoProviderOptions(caps.video_parameter_rules, getVideoEffectiveMode(node), values.provider_options)
        }
      }
    }
    if (node.type === 'image') {
      const formats = getImageOutputFormats(node)
      const format = String(node.config.output_format || '')
      if (enabledModels.value.length && format && !formats.includes(format)
        && (formats.length || format === 'gif' || format === 'mp3')) {
        delete node.config.output_format
        delete node.inputs?.output_format
      }
      const qualities = getNodeQualityOptions(node)
      if (!qualities.length) delete node.config.quality
      else if (!qualities.includes(String(node.config.quality || ''))) {
        node.config.quality = qualities.includes('medium') ? 'medium' : qualities[0]
      }
    }
    const options = node.type === 'video' ? getCompatibleVideoResolutions(node) : getNodeResolutionOptions(node)
    if (!options.length) {
      node.config.resolution = ''
      node.config.size = ''
      return
    }
    if (!options.includes(String(node.config.resolution || ''))) {
      node.config.resolution = resolveModelCode(String(node.config.model || '')) === 'doubao-seedream-5-0-pro'
        ? '2k'
        : options[0] || (node.type === 'video' ? '720p' : '2k')
    }
    if (node.type === 'image' && resolveModelCode(String(node.config.model || '')) === 'doubao-seedream-5-0-pro') {
      node.config.size = node.config.resolution
    }
    if (selectedChannelChoices(node)) {
      ensureCompatibleNodeDuration(node)
      ensureCompatibleNodeRatio(node)
    }
  }

  return {
    isMiniMaxH3Node,
    getNodeVideoParameterConstraint,
    getNodeRatioOptions,
    ensureCompatibleNodeRatio,
    getNodeResolutionOptions,
    getNodeQualityOptions,
    getImageOutputFormats,
    getNodeDurationOptions,
    ensureCompatibleNodeDuration,
    ensureCompatibleNodeResolution
  }
}
