import { ref } from 'vue'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import type { EnabledModel } from '../../../entities/generation-model/model/catalog.ts'
import { filterModelPickerValues, modelCodeForUiValue, modelDisplayName, modelPickerMetadata, modelPickerValueForUiValue } from '../../../entities/generation-model/model/catalog.ts'
import { videoModelOptions, videoModelCapabilities } from './generation-catalog.ts'

export const createCanvasModelCatalog = (options: {
  fetchEnabledModels: (options?: { force?: boolean }) => Promise<EnabledModel[]>
  getCompatibleImageModels: (node: CanvasNode) => string[]
  getCompatibleVideoModels: (node: CanvasNode) => string[]
  getVirtualHumanAssetConfigError: (node: CanvasNode) => string
  getVideoEditConfigError: (node: CanvasNode) => string
}) => {
  const { fetchEnabledModels, getCompatibleImageModels, getCompatibleVideoModels, getVirtualHumanAssetConfigError, getVideoEditConfigError } = options
  const unique = <T>(items: T[]) => Array.from(new Set(items))
  const enabledModels = ref<EnabledModel[]>([])
  const modelCatalogLoaded = ref(false)
  const modelCatalogLoading = ref(false)
  const modelCatalogError = ref('')

  const getCompatibleNodeModelOptions = (node: CanvasNode) => {
    if (node.type === 'image') return getCompatibleImageModels(node)
    if (node.type === 'video') return getCompatibleVideoModels(node)
    const type = node.type === 'music' ? 'audio' : 'text'
    return enabledModels.value
      .filter(model => model.model_type === type
        && (node.type !== 'scene3d' || model.capabilities?.modes?.includes('scene3d')))
      .map(model => model.code)
  }

  const getNodeModelOptions = (node: CanvasNode) => {
    // Only the current user's server catalog can authorize model choices.
    return modelCatalogLoaded.value && !modelCatalogLoading.value
      ? filterModelPickerValues(getCompatibleNodeModelOptions(node), enabledModels.value)
      : []
  }

  const getModelDisplayName = (value: string) => (
    modelDisplayName(
      enabledModels.value,
      value
    )
  )

  const getFallbackVideoModelCapability = (value: string) => {
    const pickerValue = modelPickerValueForUiValue(value)
    const configuredValue = videoModelOptions.find((option) => (
      modelCodeForUiValue(option) === value
    )) || pickerValue
    const capability = (
      videoModelCapabilities[value]
      || videoModelCapabilities[configuredValue]
      || (
        pickerValue === 'HappyHorse 1.1'
          ? videoModelCapabilities['HappyHorse 1.1 T2V']
          : pickerValue === 'HappyHorse 1.0'
            ? videoModelCapabilities['HappyHorse T2V']
            : undefined
      )
    )
    if (!capability) return {}
    return {
      resolutions: capability.resolutions,
      durations: capability.durations,
      usage_notes: capability.usageNotes,
      parameters: capability.generateAudio
        ? ['generate_audio']
        : []
    }
  }

  const metadataCache = new Map<string, ReturnType<typeof modelPickerMetadata>>()
  const getModelPickerMetadata = (value: string) => {
    if (metadataCache.has(value)) return metadataCache.get(value)!
    const metadata = modelPickerMetadata(
      enabledModels.value,
      value,
      getFallbackVideoModelCapability(value)
    )

    metadataCache.set(value, metadata)
    return metadata
  }

  const getModelOptionBadges = (value: string) => (
    getModelPickerMetadata(value).badges
  )

  const getModelOptionNotes = (value: string) => (
    getModelPickerMetadata(value).notes
  )

  const getNodeModelBlockingNotice = (node: CanvasNode) => {
    if (node.type !== 'video') return ''
    return (
      getVirtualHumanAssetConfigError(node)
      || getVideoEditConfigError(node)
    )
  }

  const isNodeModelSelected = (node: CanvasNode, value: string) => (
    modelPickerValueForUiValue(String(node.config.model || ''))
    === modelPickerValueForUiValue(value)
  )

  const getNodeModelOptionNotes = (
    node: CanvasNode,
    value: string
  ) => unique([
    isNodeModelSelected(node, value)
      ? getNodeModelBlockingNotice(node)
      : '',
    ...getModelOptionNotes(value)
  ].filter(Boolean))

  const getModelOptionBadgeKind = (badge: string) => {
    if (badge === '可生成音频') return 'audio'
    if (badge.includes('秒') || badge.includes('时长')) return 'duration'
    return 'resolution'
  }

  const loadModelCatalog = async (force = false) => {
    const hadLoadedCatalog = modelCatalogLoaded.value
    if (!hadLoadedCatalog) modelCatalogLoading.value = true
    modelCatalogError.value = ''
    try {
      const models = await fetchEnabledModels({ force: force || !hadLoadedCatalog })
      if (JSON.stringify(models) !== JSON.stringify(enabledModels.value)) {
        metadataCache.clear()
        enabledModels.value = models
      }
      modelCatalogLoaded.value = true
    } catch (error) {
      if (hadLoadedCatalog) return
      enabledModels.value = []
      modelCatalogLoaded.value = false
      modelCatalogError.value = (
        error instanceof Error
          ? error.message
          : '模型状态加载失败'
      )
    } finally {
      modelCatalogLoading.value = false
    }
  }

  let modelCatalogRequest: Promise<void> | null = null

  const ensureModelCatalog = () => {
    if (modelCatalogLoaded.value) return Promise.resolve()
    if (!modelCatalogRequest) {
      modelCatalogRequest = loadModelCatalog().finally(() => {
        modelCatalogRequest = null
      })
    }
    return modelCatalogRequest
  }

  const refreshModelCatalog = () => {
    if (modelCatalogRequest) return modelCatalogRequest
    modelCatalogRequest = loadModelCatalog(true).finally(() => {
      modelCatalogRequest = null
    })
    return modelCatalogRequest
  }

  return {
    enabledModels,
    modelCatalogLoaded,
    modelCatalogLoading,
    modelCatalogError,
    getNodeModelOptions,
    getModelDisplayName,
    getModelOptionBadges,
    getModelOptionNotes,
    getNodeModelBlockingNotice,
    isNodeModelSelected,
    getNodeModelOptionNotes,
    getModelOptionBadgeKind,
    ensureModelCatalog,
    refreshModelCatalog
  }
}
