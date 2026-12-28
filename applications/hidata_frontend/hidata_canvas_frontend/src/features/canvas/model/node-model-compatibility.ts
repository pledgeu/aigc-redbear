import { isHubModel } from '../../../shared/lib/hub-model.ts'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import { imageSizeIsRatio } from '@hidata/frontend-sdk/image-parameters'
import {
  modelByUiValue,
  isModelVisible,
  imageRuntimeModelForUiValue,
  modelCapabilities,
  modelCodeForUiValue,
  modelPickerValueForUiValue,
  uniqueModelPickerValues
} from '../../../entities/generation-model/model/catalog.ts'
import { unique } from './canvas-session'
import { catalogFields, catalogFieldIssue } from './catalog-fields.ts'
import { canvasVideoChoices } from './model-menu.ts'
import {
  audioReferenceVideoModels,
  imageModelCapabilities,
  imageModelOptions,
  isSeedance25OmniModel,
  videoModelCapabilities
} from './generation-catalog.ts'
import { isAiUpscaleNode } from './image-tools/upscale'
import type { createCanvasModelCatalog } from './model-catalog-controller'
import type { createCanvasModelParameters } from './model-parameters'
import type { createCanvasReferenceResolver } from './reference-resolver'
import { isSubtitleRemovalNode } from './video-subtitle'

type ModelCatalog = ReturnType<typeof createCanvasModelCatalog>
type ModelParameters = ReturnType<typeof createCanvasModelParameters>
type ReferenceResolver = ReturnType<typeof createCanvasReferenceResolver>

// Chooses which catalog models a canvas node may use for its current
// references, and maps picker selections to the runtime model variant.

export const createCanvasNodeModelCompatibility = (
  options: Pick<ModelCatalog, 'enabledModels' | 'modelCatalogLoaded' | 'modelCatalogLoading' | 'getNodeModelOptions' | 'getModelDisplayName'>
    & Pick<ReferenceResolver, 'getPromptReferenceItems' | 'getVideoReferenceItems' | 'getEffectiveVideoInputUrls' | 'getVideoEffectiveMode' | 'videoModeForReferenceCount' | 'ensureCompatibleVideoReferenceMode' | 'isAssetReferenceUrl'>
    & Pick<ModelParameters, 'ensureCompatibleNodeRatio' | 'ensureCompatibleNodeDuration' | 'ensureCompatibleNodeResolution'>
    & {
      normalizeReferences: (value: unknown) => string[]
      getEffectiveAudioInputUrls?: ReferenceResolver['getEffectiveAudioInputUrls']
      resolvePromptMentionAssets: (node: CanvasNode) => { audios: Array<{ url: string }>; videos: Array<{ url: string }> }
    }
) => {
  const {
    enabledModels,
    modelCatalogLoaded,
    modelCatalogLoading,
    getNodeModelOptions,
    getModelDisplayName,
    getPromptReferenceItems,
    getVideoReferenceItems,
    getEffectiveVideoInputUrls,
    getVideoEffectiveMode,
    videoModeForReferenceCount,
    ensureCompatibleVideoReferenceMode,
    isAssetReferenceUrl,
    ensureCompatibleNodeRatio,
    ensureCompatibleNodeDuration,
    ensureCompatibleNodeResolution,
    normalizeReferences,
    resolvePromptMentionAssets
  } = options

  const getCompatibleImageModels = (node: CanvasNode) => {
    const referenceCount = getPromptReferenceItems(node).length
    const hasReferences = referenceCount > 0
    const candidates = enabledModels.value
      .filter((item) => item.model_type === 'image')
      .map((item) => item.code)
    const compatible = candidates.filter((model) => {
      if (model === 'Grok 2 Image') return true
      const catalogMaximum = modelCapabilities(
        enabledModels.value,
        model
      ).max_reference_images
      if (
        hasReferences
        && Number.isInteger(catalogMaximum)
        && referenceCount > Number(catalogMaximum)
      ) return false
      const capability = imageModelCapabilities[model]
      if (!capability) {
        const modes = modelCapabilities(
          enabledModels.value,
          model
        ).modes
        if (!Array.isArray(modes) || !modes.length) return true
        return hasReferences
          ? modes.includes('image_edit') || modes.includes('image_to_image')
          : modes.includes('text_to_image')
      }
      return hasReferences ? capability.reference : capability.text
    })
    return uniqueModelPickerValues(compatible, enabledModels.value)
  }

  // The toolbar creates edges before the input cache is populated.
  // Include previews in all picker checks, never in submission URLs.
  const selectionAudioCount = (node: CanvasNode, mentioned: string[]) => (
    options.getEffectiveAudioInputUrls?.(node, mentioned, 'selection')
    ?? unique([...mentioned, ...normalizeReferences([node.inputs.audio_urls, node.inputs.audio_url])])
  ).length

  // A video mode alone cannot express combined inputs such as a portrait and
  // a voice track. Show the missing media before scheduling a quote.
  const requiredVideoInputIssue = (node: CanvasNode, selection: string) => {
    if (node.type !== 'video') return ''
    const roles = modelCapabilities(enabledModels.value, selection).file_inputs?.roles
    const required = roles?.filter(role => role.required)
    if (!required?.length) return ''
    const mentions = resolvePromptMentionAssets(node)
    const missing = new Set<string>()
    for (const { type } of required) {
      if (type === 'image' && !getVideoReferenceItems(node).length) missing.add('图片')
      if (type === 'audio' && !selectionAudioCount(node, mentions.audios.map(item => item.url))) missing.add('音频')
      if (type === 'video' && !getEffectiveVideoInputUrls(node, mentions.videos.map(item => item.url), 'selection').length) missing.add('视频')
    }
    return missing.size ? '请添加参考' + [...missing].join('和') : ''
  }

  const seedance25ReferenceIssue = (node: CanvasNode, selection: string) => {
    if (node.type !== 'video' || !isSeedance25OmniModel(selection)) return
    const caps = modelCapabilities(enabledModels.value, selection)
    const mentions = resolvePromptMentionAssets(node)
    const mentioned = mentions.audios.map(item => item.url)
    const audio = selectionAudioCount(node, mentioned)
    const video = getEffectiveVideoInputUrls(node, mentions.videos.map(item => item.url), 'selection').length
    const images = getVideoReferenceItems(node).length
    if (audio > Math.min(10, caps.max_reference_audios ?? 0)
      || video > Math.min(10, caps.max_reference_videos ?? 0)
      || images > Math.min(30, caps.max_reference_images ?? 30)
      || audio + video + images > Math.min(50, caps.max_reference_materials ?? 50)) {
      return '参考素材数量超过当前模型限制，请减少素材或更换模型'
    }
    if (audio || video) return caps.modes?.includes('reference_to_video') ? '' : '当前模型暂不支持全能参考'
  }

  const getCompatibleVideoModels = (node: CanvasNode) => {
    const imageReferenceCount = getVideoReferenceItems(node).length
    const mentionAssets = resolvePromptMentionAssets(node)
    const videoReferenceCount = getEffectiveVideoInputUrls(
      node,
      mentionAssets.videos.map((item) => item.url)
    ).length
    const audioReferenceCount = selectionAudioCount(node, mentionAssets.audios.map(item => item.url))
    const effectiveReferenceMode = getVideoEffectiveMode(node)
    const hasAnyReferences = (
      imageReferenceCount > 0
      || videoReferenceCount > 0
      || audioReferenceCount > 0
    )
    const desiredMode = videoReferenceCount > 0
      ? 'v2v'
      : effectiveReferenceMode === 'first_frame' || effectiveReferenceMode === 'first_last'
        ? 'i2v'
      : imageReferenceCount <= 0
        ? 't2v'
        : effectiveReferenceMode === 'omni_reference'
          ? 'r2v'
          : videoModeForReferenceCount(imageReferenceCount)
    const candidates = enabledModels.value
      .filter((item) => (
        item.model_type === 'video'
        && !item.code.startsWith('happyhorse-')
      ))
      .map((item) => item.code)
    const selectedModelCode = modelCodeForUiValue(
      String(node.config.model || '')
    )
    const compatible = candidates.filter((model) => {
      const referenceIssue = seedance25ReferenceIssue(node, model)
      if (referenceIssue !== undefined) return !referenceIssue
      const catalogCapabilities = modelCapabilities(enabledModels.value, model)
      const referenceMode = catalogCapabilities.modes?.includes('reference_to_video')
      const supportsAudioEdit = isHubModel(model) && catalogCapabilities.modes?.includes('video_to_video')
      if (audioReferenceCount > 0 && !audioReferenceVideoModels.has(model)
        && !((referenceMode || supportsAudioEdit) && catalogCapabilities.max_reference_audios)) return false
      const catalogMaximum = (
        catalogCapabilities
          .max_reference_images
      )
      if (
        Number.isInteger(catalogMaximum)
        && imageReferenceCount
        > Number(catalogMaximum)
      ) return false
      const catalogVideoMaximum = (
        catalogCapabilities
          .max_reference_videos
      )
      if (
        Number.isInteger(catalogVideoMaximum)
        && videoReferenceCount
        > Number(catalogVideoMaximum)
      ) return false
      const catalogAudioMaximum = (
        catalogCapabilities
          .max_reference_audios
      )
      if (
        Number.isInteger(catalogAudioMaximum)
        && audioReferenceCount
        > Number(catalogAudioMaximum)
      ) return false
      if (
        (
          model === 'HappyHorse 1.1 R2V'
          || model === 'HappyHorse R2V'
        )
        && effectiveReferenceMode !== 'omni_reference'
      ) return false
      const capability = videoModelCapabilities[model]
      if (!capability) {
        const modes = catalogCapabilities.modes
        if (!Array.isArray(modes) || !modes.length) return true
        if (!hasAnyReferences) return true
        if (isHubModel(model) && referenceMode && (
          audioReferenceCount || videoReferenceCount || imageReferenceCount
        )) return true
        if (
          modelCodeForUiValue(model) === selectedModelCode
          && modes.every((mode) => (
            mode === 'video_to_video'
            || mode === 'video_edit'
            || mode === 'video_extend'
          ))
        ) return true
        const catalogMode = desiredMode === 't2v'
          ? 'text_to_video'
          : desiredMode === 'i2v'
            ? 'image_to_video'
            : desiredMode === 'r2v'
              ? 'reference_to_video'
              : 'video_to_video'
        if (modes.includes('first_last') && desiredMode === 'i2v') {
          return effectiveReferenceMode === 'first_last' || modes.includes('image_to_video')
        }
        if (catalogMode === 'video_to_video' && (modes.includes('video_edit') || modes.includes('video_extend'))) return true
        return modes.includes(catalogMode)
      }
      if (!hasAnyReferences) return true
      if (
        modelCodeForUiValue(model) === selectedModelCode
        && capability.modes.every((mode) => mode === 'v2v')
      ) return true
      return (
        capability.modes.includes('any')
        || capability.modes.includes(desiredMode)
      )
    })
    return uniqueModelPickerValues(compatible, enabledModels.value)
  }

  const resolveImageRuntimeModel = (
    node: CanvasNode,
    selection: string,
    hasReferences = getPromptReferenceItems(node).length > 0
  ) => {
    const pickerValue = modelPickerValueForUiValue(selection)
    const runtime = imageRuntimeModelForUiValue(enabledModels.value, pickerValue, hasReferences)
    if (runtime) return runtime
    const variants = unique([
      ...imageModelOptions,
      ...enabledModels.value
        .filter((model) => model.model_type === 'image')
        .map((model) => model.code)
    ]).filter(
      (model) => (
        modelPickerValueForUiValue(model)
        === pickerValue
      )
    )
    if (!variants.length) return selection
    if (hasReferences) {
      return (
        variants.find((model) => (
          model.toLowerCase().endsWith(' edit')
          || model.toLowerCase().endsWith('image-edit')
          || modelCapabilities(enabledModels.value, model)
            .modes?.includes('image_edit')
        ))
        || variants.find((model) => (
          imageModelCapabilities[model]?.reference
        ))
        || selection
      )
    }
    return (
      variants.find((model) => (
        imageModelCapabilities[model]?.text
        && !model.toLowerCase().endsWith(' edit')
      ))
      || variants.find((model) => (
        model.toLowerCase().endsWith('text-to-image')
        || modelCapabilities(enabledModels.value, model)
          .modes?.includes('text_to_image')
      ))
      || variants.find((model) => (
        imageModelCapabilities[model]?.text
      ))
      || selection
    )
  }

  const resolveVideoRuntimeModel = (
    node: CanvasNode,
    selection: string
  ) => {
    const pickerValue = modelPickerValueForUiValue(selection)
    const happyHorsePrefix = pickerValue === 'HappyHorse 1.1'
      ? 'HappyHorse 1.1'
      : pickerValue === 'HappyHorse 1.0'
        ? 'HappyHorse'
        : ''
    if (!happyHorsePrefix) return selection
    if (getEffectiveVideoInputUrls(node).length) {
      // HappyHorse exposes video editing as a dedicated 1.0 runtime model.
      // A video input must never be routed to the family T2V/I2V/R2V
      // variants, even for legacy nodes that do not carry taskMode flags.
      return 'HappyHorse Video Edit'
    }
    const references = getVideoReferenceItems(node)
    if (!references.length) return `${happyHorsePrefix} T2V`
    // Resolve against the HappyHorse rules even while the node still holds
    // the previously selected model. Two references never represent
    // first/last frames for HappyHorse, so they must select R2V directly.
    if (
      references.length >= 2
      || references.some((item) => (
        isAssetReferenceUrl(item.url)
      ))
      || node.config.generation_mode === 'omni_reference'
    ) {
      return `${happyHorsePrefix} R2V`
    }
    return `${happyHorsePrefix} I2V`
  }

  const resolveNodeRuntimeModel = (
    node: CanvasNode,
    selection: string
  ) => {
    if (node.type === 'image') {
      return resolveImageRuntimeModel(node, selection)
    }
    if (node.type === 'video') {
      return resolveVideoRuntimeModel(node, selection)
    }
    return selection
  }

  const hasUnsupportedSd25Video = (node: CanvasNode, selection: string) => (
    node.type === 'video'
    && (
      // SD2.5 is the legacy per-call route. Keep saved SD2.5 nodes intact
      // even when the refreshed catalog only exposes the new shared family;
      // its contract never accepts video references.
      modelPickerValueForUiValue(selection) === 'SD2.5'
      || (
        ['jinchuan-seedance-2-5', 'xiaojuzi-seedance-2-5-full'].includes(modelCodeForUiValue(selection))
        && modelCapabilities(enabledModels.value, selection).max_reference_videos === 0
      )
    )
    && getEffectiveVideoInputUrls(node, resolvePromptMentionAssets(node).videos.map((item) => item.url)).length > 0
  )

  // modelByUiValue deliberately falls back to a sibling for the family label.
  // A text-to-image sibling cannot authorize editing (or vice versa).
  const imageRouteIssue = (node: CanvasNode, selection: string) => {
    if (node.type !== 'image') return ''
    // The existing Grok 2 execution builder explicitly sends no references.
    const count = selection === 'Grok 2 Image' ? 0 : getPromptReferenceItems(node).length
    const runtime = resolveImageRuntimeModel(node, selection, count > 0)
    const model = modelByUiValue(enabledModels.value, runtime)
    if (!model || model.model_type !== 'image' || !isModelVisible(model)) return '当前模型不可用，请手动选择其他模型'
    const { modes, max_reference_images: maximum } = model.capabilities || {}
    // Old catalogs may omit modes. Only infer a mode for explicit split codes.
    const supportsText = modes?.length ? modes.includes('text_to_image') : !model.code.endsWith('-image-edit')
    const supportsEdit = modes?.length ? modes.includes('image_edit') || modes.includes('image_to_image') : !model.code.endsWith('-text-to-image')
    if (!count && !supportsText) return '当前模型需要参考图，请添加图片或选择文生图模型'
    if (count && (!supportsEdit || maximum === 0)) return '当前模型不支持参考图，请移除图片或选择图片编辑模型'
    if (typeof maximum === 'number' && count > maximum) return `当前模型最多支持 ${maximum} 张参考图，请减少图片或更换模型`
    return ''
  }

  const isNodeModelOptionDisabled = (
    node: CanvasNode,
    selection: string
  ) => (
    !modelCatalogLoaded.value
    || modelCatalogLoading.value
    || hasUnsupportedSd25Video(node, selection)
    || !!requiredVideoInputIssue(node, selection)
    || !!seedance25ReferenceIssue(node, selection)
    || (node.type === 'image'
      ? !!imageRouteIssue(node, selection)
      : !modelByUiValue(enabledModels.value, resolveNodeRuntimeModel(node, selection)))
  )

  const nodeCatalogFields = (node: CanvasNode) => {
    const model = modelByUiValue(enabledModels.value, String(node.config.model || ''))
    const params = node.type === 'text' ? {
      max_tokens: node.config.max_tokens,
      reasoning_effort: node.config.reasoning_effort,
      ...node.config.params,
    } : node.config.params
    return catalogFields(model, params)
  }

  const getNodeModelDisabledReason = (
    node: CanvasNode,
    selection: string
  ) => {
    if (modelCatalogLoading.value) return '正在同步可用模型'
    if (!modelCatalogLoaded.value) return '请先同步可用模型'
    if (!selection) return getNodeModelOptions(node).length ? '请选择模型' : '当前账号暂无适用的模型'
    if (selection === node.config.model) {
      const issue = catalogFieldIssue(nodeCatalogFields(node))
      if (issue) return issue
    }
    if (hasUnsupportedSd25Video(node, selection)) return 'SD2.5 当前渠道暂不支持视频参考，请移除参考视频或选择支持视频参考的模型'
    return requiredVideoInputIssue(node, selection) || seedance25ReferenceIssue(node, selection)
      || imageRouteIssue(node, selection) || '当前模型不可用，请手动选择其他模型'
  }

  const hasReplacementModel = (node: CanvasNode) =>
    !!node.data?.elementReplacementSource && node.config.model === node.data.elementReplacementSource.model

  const isNodeSelectedModelDisabled = (
    node: CanvasNode
  ) => hasReplacementModel(node)
    ? !modelCatalogLoaded.value || !enabledModels.value.some(model => model.code === modelCodeForUiValue(String(node.config.model || '')))
    : isNodeModelOptionDisabled(node, String(node.config.model || ''))
      || Boolean(catalogFieldIssue(nodeCatalogFields(node)))

  const getNodeSelectedModelDisplayName = (node: CanvasNode) => {
    if (isAiUpscaleNode(node)) return '图片超分'
    if (modelCatalogLoading.value) return '正在加载模型…'
    if (modelCatalogLoaded.value && hasUnsupportedSd25Video(node, String(node.config.model || ''))) {
      return getModelDisplayName(String(node.config.model || ''))
    }
    if (!String(node.config.model || '').trim()) {
      return modelCatalogLoaded.value && !getNodeModelOptions(node).length ? '暂无可用模型' : '请选择模型'
    }
    return getModelDisplayName(String(node.config.model || ''))
  }

  const ensureCompatibleNodeModel = (node: CanvasNode) => {
    // Keep the saved selection and inputs so unsupported media cannot silently
    // switch this request to a differently priced provider/model.
    if (hasUnsupportedSd25Video(node, String(node.config.model || ''))) return
    // Studio jobs have an explicit Image2 Low / 2K contract. Availability is
    // checked by generation-controller; do not silently fall back to a different model.
    if (node.data?.characterSheet || (node.data?.hiddenFromCanvas && ['character-portrait', 'image2-low-2k'].includes(node.data?.characterGenerationPreset))) return
    if (isSubtitleRemovalNode(node) || isAiUpscaleNode(node)) return
    if (node.type !== 'image' && node.type !== 'video') return
    if (node.type === 'video') {
      ensureCompatibleVideoReferenceMode(node)
    }
    const options = getNodeModelOptions(node)
    const currentPickerValue = modelPickerValueForUiValue(String(node.config.model || ''))
    const currentOption = options.find((option) => (
      modelPickerValueForUiValue(option)
      === currentPickerValue
    ))
    // A sticker must use the Image2.6 text/edit routes. Loading or losing
    // model access must not replace the requested animation with a paid still.
    if (!currentOption && node.config.output_format === 'gif'
      && modelPickerValueForUiValue(String(node.config.model || '')) === 'Image2.6') return
    // Account catalog changes require an explicit new selection.
    if (!currentOption || (enabledModels.value.length && imageRouteIssue(node, currentOption))) return
    const selectedValue = currentOption
    // Replacement results carry the exact catalog route selected and priced by the editor.
    if (selectedValue && !hasReplacementModel(node)) {
      node.config.model = resolveNodeRuntimeModel(
        node,
        selectedValue
      )
    }
    if (node.type === 'video') ensureCompatibleVideoReferenceMode(node)
    const selectedModelCode = modelCodeForUiValue(
      String(node.config.model || '')
    )
    if (
      selectedModelCode === 'wan2-2-animate-mix'
      || (
        selectedModelCode === 'kling-v3-omni'
        && getEffectiveVideoInputUrls(node).length > 0
      )
    ) {
      node.config.generate_audio = false
    }
    if (node.type === 'image') {
      node.config.imageEditMode = (
        getPromptReferenceItems(node).length > 0
      ) ? 'edit' : 'generate'
    }
    ensureCompatibleNodeRatio(node)
    ensureCompatibleNodeDuration(node)
    ensureCompatibleNodeResolution(node)
  }

  // Initial selection belongs to new nodes only. Saved jobs keep their original
  // identity when credentials, pricing or access change.
  const selectInitialModel = (node: CanvasNode, overrides: Record<string, unknown> = {}) => {
    if (node.config.model || 'model' in overrides || !modelCatalogLoaded.value) return
    const available = getNodeModelOptions(node).filter(value => !isNodeModelOptionDisabled(node, value))
    const choices = node.type === 'video' ? canvasVideoChoices(available, modelCodeForUiValue) : available
    const first = choices.find(value => {
      if (node.type !== 'video') return true
      const modes = modelCapabilities(enabledModels.value, value).modes
      return getVideoReferenceItems(node).length || !modes?.length || modes.includes('text_to_video')
    }) || choices[0]
    if (!first) return
    const selected = resolveNodeRuntimeModel(node, first)
    const defaults = modelByUiValue(enabledModels.value, selected)?.default_params || {}
    node.config.model = selected
    for (const key of ['ratio', 'resolution', 'duration', 'quality', 'generate_audio', 'max_tokens', 'output_format']) {
      if (!(key in overrides) && defaults[key] != null) node.config[key] = defaults[key]
    }
    if (defaults.aspect_ratio && !defaults.ratio && !('ratio' in overrides)) {
      node.config.ratio = defaults.aspect_ratio
    }
    if (node.type === 'image' && defaults.size) {
      const key = imageSizeIsRatio(modelCapabilities(enabledModels.value, selected)) ? 'ratio' : 'resolution'
      if (!defaults[key] && !(key in overrides)) node.config[key] = defaults.size
    }
    ensureCompatibleNodeModel(node)
  }

  return {
    nodeCatalogFields,
    selectInitialModel,
    getCompatibleImageModels,
    getCompatibleVideoModels,
    resolveNodeRuntimeModel,
    isNodeModelOptionDisabled,
    getNodeModelDisabledReason,
    isNodeSelectedModelDisabled,
    getNodeSelectedModelDisplayName,
    ensureCompatibleNodeModel
  }
}
