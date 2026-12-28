import { isHubModel } from '../../../shared/lib/hub-model.ts'
import type {
  CanvasEdge,
  CanvasNode
} from '../../../entities/canvas/model/types'
import {
  modelCodeForUiValue,
  modelPickerValueForUiValue
} from '../../../entities/generation-model/model/catalog'
import {
  getNodeOutputUrl,
  hasUploadedMedia
} from './media-presentation'
import type {
  ArkPortraitMode,
  ArkVirtualHumanAsset
} from './portrait-assets'
import type {
  UpstreamImageReference
} from './reference-graph'
import {
  normalizeCanvasReferences
} from './reference-graph'
import { imageInputReferences } from './image-references'
import {
  videoGenerationModes,
  videoReferenceModes,
  isSeedance25OmniModel,
  getSupportedVideoGenerationModes
} from './generation-catalog'
import type {
  VideoGenerationMode
} from './generation-catalog'

export type VideoReferenceItem = {
  nodeId: string
  url: string
  previewUrl?: string
  kind: 'image' | 'video'
  role: (
    | 'first_frame'
    | 'last_frame'
    | 'reference_image'
    | 'reference_video'
  )
  label: string
}

export type CanvasPromptReferenceItem = VideoReferenceItem | {
  nodeId: string
  url: string
  previewUrl?: string
  kind: 'audio'
  role: 'reference_audio'
  label: string
}

type MentionAssets = {
  audios?: Array<{ url: string }>
  images: Array<{
    nodeId: string
    url: string
  }>
  videos: Array<{
    nodeId: string
    url: string
  }>
}

type ReferenceResolverOptions = {
  getNodes: () => CanvasNode[]
  getEdges: () => CanvasEdge[]
  setEdges: (edges: CanvasEdge[]) => void
  getArkAssets: () => ArkVirtualHumanAsset[]
  collectUpstreamImageReferences: (
    node: CanvasNode
  ) => UpstreamImageReference[]
  collectUpstreamImageUrls: (
    node: CanvasNode
  ) => string[]
  extractNodeOutput: (
    node: CanvasNode,
    key: string
  ) => any
  resolveMentionAssets: (
    node: CanvasNode
  ) => MentionAssets
  getNodeVideoPoster: (
    node: CanvasNode
  ) => string
  propagateDataToNode: (
    nodeId: string
  ) => void
  resolveModelCode?: (value: string) => string
  getModelModes?: (value: string) => readonly string[] | undefined
  getModelMaxReferenceImages?: (value: string) => number | undefined
}

const unique = <T>(
  values: T[]
) => Array.from(new Set(values))

const VIDEO_GENERATION_MODE_VALUES = new Set<VideoGenerationMode>(
  videoGenerationModes.map((item) => item.value)
)

const isStableMediaUrl = (
  url: string
) => {
  const value = String(url || '').trim()
  return (
    Boolean(value)
    && !value.startsWith('blob:')
    && !value.startsWith('data:')
  )
}

// Freeze the visible image when a skill is applied. A generated result must
// not silently become the input of its own next retry.
export const bindCanvasSkillSource = (node: CanvasNode, skillId: string) => {
  const url = String(getNodeOutputUrl(node) || '')
  if (node.type !== 'image' || !skillId || !isStableMediaUrl(url)) return
  clearCanvasSkillSource(node)
  node.data = { ...node.data, skillSourceReference: { skillId, url } }
}

export const clearCanvasSkillSource = (node: CanvasNode) => {
  const previous = node.data?.skillSourceReference?.url
  if (previous) {
    node.inputs.reference_images = normalizeCanvasReferences(node.inputs.reference_images)
      .filter((url) => url !== previous)
    delete node.data?.skillSourceReference
  }
}

const explicitImageInputReferences = (
  node: CanvasNode,
  hasConnectedImageEdge: boolean
) => {
  const manualReferences = Array.isArray(
    node.data?.manualReferenceAssets
  )
    ? node.data.manualReferenceAssets.flatMap(
        (item: any) => normalizeCanvasReferences(item?.url)
      )
    : []
  const homeReferences = Array.isArray(
    node.data?.homeReferenceAssets
  )
    ? node.data.homeReferenceAssets.flatMap(
        (item: any) => normalizeCanvasReferences(
          item?.url
        )
      )
    : []
  const operationReferences = normalizeCanvasReferences([
    node.data?.outpaintCanvas?.layoutGuideUrl,
    node.data?.inpaint?.guideUrl,
    node.data?.inpaint?.maskUrl
  ])
  const skillSource = node.data?.skillSourceReference
  const skillReferences = skillSource?.skillId
    && String(node.inputs.prompt || '').includes(`@{技能:${skillSource.skillId}|`)
    ? normalizeCanvasReferences(skillSource.url)
    : []
  // For standalone/legacy image-edit nodes, inputs.reference_images is the
  // only source of truth. Once graph edges exist, that array is a derived
  // cache which older Canvas builds appended to forever; using it would
  // resubmit deleted or replaced URLs and make the backend reject the task.
  const ownOutputUrl = getNodeOutputUrl(node)
  const standaloneReferences = hasConnectedImageEdge
    ? []
    : imageInputReferences(node.inputs).filter((url) => (
        (url !== ownOutputUrl && url !== skillSource?.url)
        || manualReferences.includes(url)
      ))
  return unique([
    ...standaloneReferences,
    ...manualReferences,
    ...homeReferences,
    ...skillReferences,
    ...operationReferences,
    // Uploaded source nodes edit their own image even without an explicit
    // mention or edge. Generated outputs remain opt-in references.
    ...(node.type === 'image' && hasUploadedMedia(node) && ownOutputUrl
      ? [ownOutputUrl]
      : [])
  ])
}

const manualImageReferences = (
  node: CanvasNode
) => (Array.isArray(node.data?.manualReferenceAssets)
  ? node.data.manualReferenceAssets
  : [])
  .flatMap((item: any, index: number) => {
    const url = normalizeCanvasReferences(item?.url)[0]
    if (!url) return []
    return [{
      nodeId: String(item?.nodeId || `manual-reference-${node.id}-${index}`),
      url,
      previewUrl: String(item?.previewUrl || url),
      label: String(item?.name || `参考 ${index + 1}`)
    }]
  })

export const createCanvasReferenceResolver = (
  options: ReferenceResolverOptions
) => {
  const isOmniReferenceVideo = (node: CanvasNode) => {
    const model = String(node.config.model || '')
    const code = options.resolveModelCode?.(model) || model
    return node.type === 'video' && (isSeedance25OmniModel(code) || (
      isHubModel(code) && options.getModelModes?.(model)?.includes('reference_to_video')
      && !options.getModelModes?.(model)?.some(mode => ['video_edit', 'video_extend', 'video_to_video'].includes(mode))
    ))
  }

  // Preserve mention order. Connected files supersede stale URLs stored by
  // older drafts, including files replaced while a new upload is pending.
  const getEffectiveAudioInputUrls = (
    node: CanvasNode,
    mentionedUrls: string[] = [],
    purpose: 'submission' | 'selection' = 'submission'
  ) => {
    const edges = options.getEdges().filter(edge => edge.target === node.id && edge.targetInput === 'audio_url')
    const urls = edges.length ? edges.flatMap(edge => {
      const source = options.getNodes().find(item => item.id === edge.source && item.type === 'music')
      return source ? normalizeCanvasReferences(getNodeOutputUrl(source)) : []
    }) : normalizeCanvasReferences([node.inputs.audio_urls, node.inputs.audio_url])
    const references = unique([...mentionedUrls, ...urls])
    return purpose === 'selection' ? references : references.filter(isStableMediaUrl)
  }

  const getSupportedModes = (node: CanvasNode) => {
    const model = String(node.config.model || '')
    return getSupportedVideoGenerationModes(
      model,
      options.resolveModelCode?.(model) || modelCodeForUiValue(model),
      options.getModelModes?.(model)
    )
  }

  // The edge is authoritative even before upload finishes. inputs.reference_images
  // is a derived cache and may still contain a disconnected source.
  const videoImageInputs = (node: CanvasNode, count = collectVideoImages(node).length) => {
    const incoming = options.getEdges().filter(edge => edge.target === node.id)
    const sources = incoming.flatMap(edge => {
      if (!['reference_images', 'image', 'images', 'image_url', 'input', ''].includes(edge.targetInput || '')) return []
      const source = options.getNodes().find(item => item.id === edge.source)
      return source?.type === 'image' || edge.targetInput === 'reference_images' ? [source] : []
    })
    const images = Math.max(count, new Set(sources).size)
    const omniReference = isOmniReferenceVideo(node)
    const mentions = images || omniReference ? options.resolveMentionAssets(node) : undefined
    const omniMedia = omniReference && (
      incoming.some(edge => edge.targetInput === 'audio_url' || edge.targetInput === 'video_url')
      || !!mentions?.audios?.length || !!mentions?.videos.length
      || normalizeCanvasReferences([node.inputs.audio_url, node.inputs.audio_urls, node.inputs.video_url, node.inputs.video_urls]).length > 0
    )
    const mixed = images > 0 && (
      incoming.some(edge => edge.targetInput === 'video_url' || edge.targetInput === 'audio_url')
      || !!mentions?.videos.length || !!mentions?.audios?.length
      || normalizeCanvasReferences([node.inputs.video_urls, node.inputs.video_url, node.inputs.audio_urls, node.inputs.audio_url]).length > 0
    )
    return { images, mixed, sources, omniMedia }
  }

  const modeIssue = (mode: VideoGenerationMode, { images, mixed, omniMedia }: ReturnType<typeof videoImageInputs>) => {
    if (omniMedia && mode !== 'omni_reference') return '使用参考音频或参考视频时，请选择全能参考'
    if (images && mode === 'text_to_video') return '请先断开参考图连线或移除参考图，再选择文生视频'
    if (mixed && (mode === 'first_frame' || mode === 'first_last' || mode === 'director')) return '图片和音视频混用时，请选择全能参考'
    if (images > 1 && mode === 'first_frame') return '图生视频只支持一张首帧图片'
    if (images > 2 && mode === 'first_last') return '首尾帧只支持两张图片'
    return ''
  }

  const isVideoGenerationModeSupported = (node: CanvasNode, mode: VideoGenerationMode) => (
    getSupportedModes(node).includes(mode) && !modeIssue(mode, videoImageInputs(node))
  )

  const compatibleMode = (node: CanvasNode, mode: VideoGenerationMode, inputs = videoImageInputs(node)): VideoGenerationMode => {
    const supported = getSupportedModes(node)
    if (inputs.omniMedia) return 'omni_reference'
    if (!inputs.images) return supported.includes(mode) ? mode : supported[0] || 'text_to_video'
    if (supported.includes(mode) && !modeIssue(mode, inputs)) return mode
    const preferred: VideoGenerationMode[] = inputs.images === 1 && !inputs.mixed
      ? ['first_frame', 'omni_reference', 'first_last', 'director']
      : ['omni_reference', 'first_last', 'director']
    // No compatible model mode: retain all materials for a model change.
    // getVideoEditConfigError blocks submission before quoting or charging.
    return preferred.find(value => supported.includes(value) && !modeIssue(value, inputs)) || 'omni_reference'
  }

  const getVideoGenerationModeOptions = (node: CanvasNode) => {
    const inputs = videoImageInputs(node)
    const supported = getSupportedModes(node)
    return videoGenerationModes.map(item => {
      const issue = modeIssue(item.value, inputs)
        || (supported.includes(item.value) ? '' : `当前模型不支持${item.label}`)
      return { ...item, disabled: !!issue, hint: issue || item.hint }
    })
  }

  const isHappyHorseNode = (
    node: CanvasNode
  ) => {
    if (node.type !== 'video') return false
    const pickerValue = modelPickerValueForUiValue(
      String(node.config.model || '')
    )
    return (
      pickerValue === 'HappyHorse 1.1'
      || pickerValue === 'HappyHorse 1.0'
    )
  }

  const getDefaultVideoModeForRefCount = (
    node: CanvasNode,
    count: number
  ) => {
    const inputs = videoImageInputs(node, count)
    return compatibleMode(node, inputs.images === 1 && !inputs.mixed ? 'first_frame' : 'omni_reference', inputs)
  }

  const getVideoModeForReferenceCount = (
    node: CanvasNode,
    count: number
  ): VideoGenerationMode => {
    const mode = String(node.config.generation_mode || '') as VideoGenerationMode
    const inputs = videoImageInputs(node, count)
    if (node.config.generation_mode_manual && VIDEO_GENERATION_MODE_VALUES.has(mode)) {
      return compatibleMode(node, mode, inputs)
    }
    if (inputs.images >= 2 || inputs.mixed || (isHappyHorseNode(node) && !inputs.images)) {
      return compatibleMode(node, 'omni_reference', inputs)
    }
    if (videoReferenceModes.some(item => item.value === mode)) return compatibleMode(node, mode, inputs)
    return compatibleMode(node, inputs.images === 1 ? 'first_frame' : 'omni_reference', inputs)
  }

  const normalizeArkAssetUri = (
    value?: string
  ) => {
    const trimmed = String(value || '').trim()
    if (!trimmed) return ''
    if (trimmed.startsWith('asset://')) {
      return trimmed
    }
    if (
      trimmed.startsWith('asset-')
      || trimmed.startsWith('ast-')
      || trimmed.startsWith('group-')
    ) return `asset://${trimmed}`
    return ''
  }

  const isAssetReferenceUrl = (
    url: string
  ) => String(url || '').startsWith('asset://')

  const getArkVirtualHumanAsset = (
    assetId: string,
    providerCode?: 'volcengine' | 'ecloud' | 'oasis' | 'rayix' | ''
  ) => options.getArkAssets().find(
    (asset) => (
      asset.id === assetId
      && (!providerCode || asset.providerCode === providerCode)
    )
  )

  const getArkVirtualHumanAssetByUrl = (
    url: string,
    providerCode?: 'volcengine' | 'ecloud' | 'oasis' | 'rayix' | ''
  ) => {
    if (!isAssetReferenceUrl(url)) {
      return undefined
    }
    return options.getArkAssets().find(
      (asset) => (
        normalizeArkAssetUri(
          asset.assetUri || asset.id
        ) === url
        && (!providerCode || asset.providerCode === providerCode)
      )
    )
  }

  const getConfiguredArkPortraitAssetIds = (
    node: CanvasNode
  ) => {
    const configured = unique((
      Array.isArray(node.config.ark_virtual_human_asset_ids)
        ? node.config.ark_virtual_human_asset_ids
        : []
    ).map((value) => String(value || '').trim()).filter(Boolean))
    const legacy = String(
      node.config.ark_virtual_human_asset_id || ''
    ).trim()
    if (configured.length && legacy && legacy !== configured[0]) {
      return [legacy]
    }
    if (configured.length) return configured
    return legacy ? [legacy] : []
  }

  const getReferencePreviewUrl = (
    url: string
  ) => {
    const asset = getArkVirtualHumanAssetByUrl(
      url
    )
    return asset
      ? (
          asset.previewUrl
          || asset.referenceUrl
          || ''
        )
      : url
  }

  const isArkSeedanceModel = (
    node: CanvasNode
  ) => {
    return Boolean(getPortraitProviderCode(node))
  }

  const getPortraitProviderCode = (
    node: CanvasNode
  ): 'volcengine' | 'ecloud' | 'oasis' | 'rayix' | '' => {
    if (node.type !== 'video') return ''
    const modelValue = String(node.config.model || '')
    const modelCode = options.resolveModelCode
      ? options.resolveModelCode(modelValue)
      : modelCodeForUiValue(modelValue)
    if (
      modelCode === 'doubao-seedance-2-0'
      || modelCode === 'doubao-seedance-2-0-fast'
      || modelCode === 'doubao-seedance-2-0-mini'
      || modelCode === 'doubao-seedance-2-5'
    ) return 'volcengine'
    if (modelCode === 'moma-seedance-2-0') return 'ecloud'
    if (modelCode === 'oasis-seedance-2-0') return 'oasis'
    if (modelCode === 'rayix-seedance-2-0') return 'rayix'
    return ''
  }

  const supportsRealPortraitMode = (
    node: CanvasNode
  ) => getPortraitProviderCode(node) === 'volcengine'

  const isVideoEditNode = (
    node: CanvasNode
  ) => (
    node.type === 'video'
    && (
      node.config.generation_mode === 'video_edit'
      || node.config.generation_mode === 'video_extend'
      || modelCodeForUiValue(
        String(node.config.model || '')
      ) === 'happyhorse-1-0-video-edit'
      || modelCodeForUiValue(
        String(node.config.model || '')
      ) === 'wan2-2-animate-mix'
      || node.data?.taskMode === 'video_edit'
      || node.data?.operation === 'video_edit'
      || node.config.operation === 'video_edit'
    )
  )

  const getArkPortraitMode = (
    node: CanvasNode
  ): ArkPortraitMode => {
    if (!isArkSeedanceModel(node)) return 'none'
    const providerCode = getPortraitProviderCode(node)
    const asset = getConfiguredArkPortraitAssetIds(node)
      .map((assetId) => getArkVirtualHumanAsset(assetId, providerCode))
      .find(Boolean)
    if (asset?.providerCode === providerCode) return asset.kind
    const mode = String(
      node.config.ark_portrait_mode || ''
    )
    const resolvedMode = (
      mode === 'real'
      || mode === 'virtual'
    )
      ? mode
      : 'none'
    return (
      resolvedMode === 'real'
      && !supportsRealPortraitMode(node)
    ) ? 'none' : resolvedMode
  }

  const getSelectedArkVirtualHumanAssets = (
    node: CanvasNode
  ) => {
    if (!isArkSeedanceModel(node)) return []
    const providerCode = getPortraitProviderCode(node)
    return getConfiguredArkPortraitAssetIds(node)
      .map((assetId) => getArkVirtualHumanAsset(assetId, providerCode))
      .filter((asset): asset is ArkVirtualHumanAsset => Boolean(asset))
  }

  const getSelectedArkVirtualHumanAssetUrls = (
    node: CanvasNode
  ) => getSelectedArkVirtualHumanAssets(node)
    .map((asset) => normalizeArkAssetUri(
      asset.assetUri || asset.id
    ))
    .filter(Boolean)

  const getSelectedArkVirtualHumanAssetUrl = (
    node: CanvasNode
  ) => getSelectedArkVirtualHumanAssetUrls(node)[0] || ''

  const getSelectedArkVirtualHumanAsset = (
    node: CanvasNode
  ) => getSelectedArkVirtualHumanAssets(node)[0]

  const isArkPortraitAssetSelected = (
    node: CanvasNode,
    assetId: string
  ) => getConfiguredArkPortraitAssetIds(node).includes(assetId)

  const setSelectedArkPortraitAssetIds = (
    node: CanvasNode,
    assetIds: string[]
  ) => {
    const normalized = unique(
      assetIds.map((value) => String(value || '').trim()).filter(Boolean)
    )
    node.config.ark_virtual_human_asset_ids = normalized
    // Keep the legacy field synchronized so older deployed clients can still
    // open and generate a workflow saved by a newer multi-select client.
    node.config.ark_virtual_human_asset_id = normalized[0] || ''
  }

  const getVirtualHumanAssetConfigError = (
    node: CanvasNode
  ) => {
    if (!isArkSeedanceModel(node)) return ''
    const mode = getArkPortraitMode(node)
    if (mode === 'none') return ''
    const assetIds = getConfiguredArkPortraitAssetIds(node)
    if (!assetIds.length) {
      return (
        '请选择已授权的'
        + (
          mode === 'real'
            ? '真人'
            : '虚拟'
        )
        + '人像资产'
      )
    }
    for (const assetId of assetIds) {
      const asset = getArkVirtualHumanAsset(
        assetId,
        getPortraitProviderCode(node)
      )
      if (!asset) {
        return '未找到当前平台的人像资产，请刷新资产列表'
      }
      if (asset.providerCode !== getPortraitProviderCode(node)) {
        return '所选人像资产与当前Seedance平台不匹配，请重新选择'
      }
      if (asset.kind !== mode) {
        return (
          `所选资产不是${
            mode === 'real' ? '真人' : '虚拟'
          }人像，请重新选择`
        )
      }
      if (
        !normalizeArkAssetUri(
          asset.assetUri || asset.id
        )
      ) {
        return (
          `人像资产「${asset.name}」`
          + '缺少有效的 assetUri，'
          + '请配置为有效的 asset:// 素材 URI 后再生成'
        )
      }
    }
    return ''
  }

  const collectVideoImages = (node: CanvasNode) => {
    if (node.type !== 'video') return []
    const mentionedImages = (
      options.resolveMentionAssets(node)
      .images
      .map((item) => ({
        nodeId: item.nodeId,
        url: item.url
      }))
    )
    const assetUrls = getSelectedArkVirtualHumanAssetUrls(node)
    const references = [
      ...options.collectUpstreamImageReferences(
        node
      ),
      ...mentionedImages,
      ...manualImageReferences(node),
      ...(
        assetUrls.map((url) => ({
          nodeId: `${node.id}-asset-${url.replace(/^asset:\/\//, '')}`,
          url
        }))
      )
    ]
    return Array.from(new Map(references.map(item => [item.url, item])).values())
  }

  const getVideoReferenceItems = (node: CanvasNode): VideoReferenceItem[] => {
    const urls = collectVideoImages(node)
    const mode = urls.some(
      (item) => isAssetReferenceUrl(item.url)
    )
      ? 'omni_reference'
      : getVideoModeForReferenceCount(
          node,
          urls.length
        )
    return urls.map((item, index) => {
      const asset = getArkVirtualHumanAssetByUrl(
        item.url,
        getPortraitProviderCode(node)
      )
      const role = (
        asset
        || mode === 'omni_reference' || mode === 'director' || mode === 'video_extend'
      )
        ? 'reference_image'
        : mode === 'first_frame'
          ? 'first_frame'
          : index === 0
            ? 'first_frame'
            : index === 1
              ? 'last_frame'
              : 'reference_image'
      const label = mode === 'omni_reference'
        ? (
            asset?.name
            || (
              urls.length === 1
                ? '全能参考'
                : `参考 ${index + 1}`
            )
          )
        : role === 'first_frame'
          ? '首帧'
          : role === 'last_frame'
            ? '尾帧'
            : `参考 ${index + 1}`
      return {
        ...item,
        kind: 'image',
        previewUrl: (
          asset?.previewUrl
          || asset?.referenceUrl
        ),
        role,
        label
      }
    })
  }

  const getPromptReferenceItems = (
    node: CanvasNode
  ): VideoReferenceItem[] => {
    if (node.type === 'video') {
      return getVideoReferenceItems(node)
    }
    if (node.type !== 'image' && node.type !== 'text' && node.type !== 'scene3d') return []
    const mentionedImages = options.resolveMentionAssets(node).images
    const upstreamReferences = options.collectUpstreamImageReferences(node)
    const hasConnectedImageEdge = options.getEdges().some(
      (edge) => (
        edge.target === node.id
        && (edge.targetInput === 'reference_images' || (
          ['image', 'images', 'image_url', 'input', ''].includes(edge.targetInput || '')
          && options.getNodes().some((source) => source.id === edge.source && source.type === 'image')
        ))
      )
    )
    const urls = unique([
      ...options.collectUpstreamImageUrls(node),
      ...mentionedImages.map((item) => item.url),
      ...explicitImageInputReferences(
        node,
        hasConnectedImageEdge
      )
    ])
    return urls.map((url, index) => ({
      // Upload preparation waits by node ID. A presentation-only target/index
      // ID would skip an upstream replacement that is still uploading.
      nodeId: upstreamReferences.find((item) => item.url === url)?.nodeId
        || mentionedImages.find((item) => item.url === url)?.nodeId
        || options.getNodes().find((source) => getNodeOutputUrl(source) === url)?.id
        || `${node.id}-${index}`,
      url,
      kind: 'image',
      role: 'reference_image',
      label: urls.length === 1
        ? '参考图'
        : `参考 ${index + 1}`
    }))
  }

  const getVideoInputReferenceItems = (
    node: CanvasNode
  ): VideoReferenceItem[] => {
    if (node.type !== 'video') return []
    const connectedEdges = options.getEdges()
      .filter((edge) => (
        edge.target === node.id
        && edge.targetInput === 'video_url'
      ))
    const connected = connectedEdges
      .map((edge) => {
        const source = options.getNodes().find(
          (item) => (
            item.id === edge.source
            && item.type === 'video'
          )
        )
        const url = source
          ? getNodeOutputUrl(source)
          : ''
        return url
          ? {
              nodeId: source?.id || edge.source,
              url,
              previewUrl: source
                ? options.getNodeVideoPoster(source)
                : ''
            }
          : null
      })
      .filter((
        item
      ): item is {
        nodeId: string
        url: string
        previewUrl: string
      } => Boolean(item))
    const mentioned = (
      options.resolveMentionAssets(node)
      .videos
      .map((item) => {
        const source = options.getNodes().find(
          (candidate) => (
            candidate.id === item.nodeId
            && candidate.type === 'video'
          )
        )
        return {
          nodeId: item.nodeId,
          url: item.url,
          previewUrl: source
            ? options.getNodeVideoPoster(source)
            : ''
        }
      })
    )
    const persisted = (
      connectedEdges.length
      || mentioned.length
    )
      ? []
      : unique([
          ...normalizeCanvasReferences(
            node.inputs.video_urls
          ),
          ...normalizeCanvasReferences(
            node.inputs.video_url
          )
        ]).map((url, index) => {
          const source = options.getNodes().find(
            (item) => (
              item.type === 'video'
              && getNodeOutputUrl(item) === url
            )
          )
          return {
            nodeId: (
              source?.id
              || `${node.id}-video-${index}`
            ),
            url,
            previewUrl: source
              ? options.getNodeVideoPoster(source)
              : ''
          }
        })
    const references = Array.from(
      new Map(
        [
          ...connected,
          ...mentioned,
          ...persisted
        ]
          .filter((item) => Boolean(item.url))
          .map((item) => [item.url, item])
      ).values()
    )
    return references.map((item, index) => ({
      ...item,
      kind: 'video',
      role: 'reference_video',
      label: node.config.generation_mode === 'video_extend'
        ? (
            references.length === 1
              ? '待延长视频'
              : `待延长视频 ${index + 1}`
          )
        : isVideoEditNode(node)
        ? (
            references.length === 1
              ? '待编辑视频'
              : `待编辑视频 ${index + 1}`
          )
        : references.length === 1
          ? '参考视频'
          : `视频 ${index + 1}`
    }))
  }

  const getEffectiveVideoInputUrls = (
    node: CanvasNode,
    mentionedUrls: string[] = [],
    purpose: 'submission' | 'selection' = 'submission'
  ) => {
    const connectedEdges = options.getEdges()
      .filter((edge) => (
        edge.target === node.id
        && edge.targetInput === 'video_url'
      ))
    const connectedUrls = connectedEdges.flatMap(
      (edge) => {
        const snapshotUrl = node.data?.elementReplacementSource?.video?.url
        if (snapshotUrl && edge.source === node.data?.elementReplacementOwner) {
          return normalizeCanvasReferences(snapshotUrl)
        }
        const source = options.getNodes().find(
          (item) => (
            item.id === edge.source
            && item.type === 'video'
          )
        )
        return source
          ? normalizeCanvasReferences(
              options.extractNodeOutput(
                source,
                edge.sourceOutput
              )
              || getNodeOutputUrl(source)
            )
          : []
      }
    )
    const graphOrLegacyUrls = (
      connectedEdges.length
    )
      ? connectedUrls
      : unique([
          ...normalizeCanvasReferences(
            node.inputs.video_urls
          ),
          ...normalizeCanvasReferences(
            node.inputs.video_url
          )
        ])
    const references = unique([
      ...graphOrLegacyUrls,
      ...mentionedUrls
    ])
    return purpose === 'selection' ? references : references.filter(isStableMediaUrl)
  }

  const videoModeForReferenceCount = (
    count: number
  ): 't2v' | 'i2v' | 'r2v' => {
    if (count <= 0) return 't2v'
    if (count === 1) return 'i2v'
    return 'r2v'
  }

  const getVideoEffectiveMode = (
    node: CanvasNode
  ): VideoGenerationMode => {
    const configuredMode = String(
      node.config.generation_mode || ''
    ) as VideoGenerationMode
    if (
      node.config.generation_mode_manual
      && VIDEO_GENERATION_MODE_VALUES.has(configuredMode)
    ) return compatibleMode(node, configuredMode)
    if (isVideoEditNode(node)) {
      return compatibleMode(node, 'video_edit')
    }
    const refs = collectVideoImages(node)
    if (refs.some(item => isAssetReferenceUrl(item.url))) return compatibleMode(node, 'omni_reference')
    return getVideoModeForReferenceCount(node, refs.length)
  }

  const ensureCompatibleVideoReferenceMode = (
    node: CanvasNode
  ) => {
    if (node.type !== 'video') return
    const configuredMode = String(node.config.generation_mode || '') as VideoGenerationMode
    const nextMode = VIDEO_GENERATION_MODE_VALUES.has(configuredMode) && !isHappyHorseNode(node)
      ? compatibleMode(node, configuredMode)
      : getVideoEffectiveMode(node)
    if (configuredMode === 'text_to_video' && nextMode !== 'text_to_video') {
      node.config.generation_mode_manual = false
    }
    node.config.generation_mode = nextMode
    node.inputs.generation_mode = nextMode
  }

  const getVideoReferenceModeText = (
    node: CanvasNode
  ) => {
    const mode = getVideoEffectiveMode(node)
    if (mode === 'director') return '导演模式'
    if (mode === 'video_extend') return '视频延长'
    if (mode === 'video_edit') return '视频编辑'
    if (mode === 'text_to_video') return '文生视频'
    const refs = getVideoReferenceItems(node)
    const hasReferenceVideo = (
      getVideoInputReferenceItems(node).length > 0
    )
    if (hasReferenceVideo && mode === 'first_frame') {
      return '全模态 · 图片1作首帧'
    }
    if (hasReferenceVideo && mode === 'first_last') {
      return '全模态 · 图片1/2作首尾帧'
    }
    if (mode === 'omni_reference') {
      return refs.length > 1
        ? `全能参考 · ${refs.length} 张`
        : '全能参考'
    }
    if (mode === 'first_last') return '首尾帧'
    if (mode === 'first_frame') return '图生视频'
    return '全能参考'
  }

  const getAudioInputReferenceItems = (
    node: CanvasNode
  ): CanvasPromptReferenceItem[] => {
    const sourceIds = new Set(options.getEdges()
      .filter((edge) => edge.target === node.id && edge.targetInput === 'audio_url')
      .map((edge) => edge.source))
    return options.getNodes().flatMap((source) => {
      if (source.type !== 'music' || !sourceIds.has(source.id) || source.status === 'uploading') return []
      const url = getNodeOutputUrl(source)
      return url ? [{
        nodeId: source.id,
        url,
        kind: 'audio' as const,
        role: 'reference_audio' as const,
        label: source.data?.fileName || source.name || '参考音色'
      }] : []
    })
  }

  const getCanvasPromptReferenceItems = (
    node: CanvasNode
  ): CanvasPromptReferenceItem[] => node.type === 'video'
    ? [
        ...getVideoReferenceItems(node),
        ...getVideoInputReferenceItems(node),
        ...getAudioInputReferenceItems(node)
      ]
    : getPromptReferenceItems(node)

  const getCanvasPromptReferenceSummary = (
    node: CanvasNode
  ) => {
    if (node.type !== 'video') {
      return (
        `${getPromptReferenceItems(node).length} `
        + '张参考图'
      )
    }
    const imageCount = (
      getVideoReferenceItems(node).length
    )
    const videoCount = (
      getVideoInputReferenceItems(node).length
    )
    const audioCount = getAudioInputReferenceItems(node).length
    if (audioCount) {
      return [
        imageCount ? getVideoReferenceModeText(node) : '',
        videoCount ? `${videoCount} 个参考视频` : '',
        `${audioCount} 个参考音色`
      ].filter(Boolean).join(' · ')
    }
    if (imageCount && videoCount) {
      return (
        `${getVideoReferenceModeText(node)}`
        + ` · ${videoCount} 个参考视频`
      )
    }
    if (videoCount) {
      return videoCount === 1
        ? '1 个参考视频'
        : `${videoCount} 个参考视频`
    }
    return getVideoReferenceModeText(node)
  }

  const getVideoEditConfigError = (
    node: CanvasNode
  ) => {
    if (node.type !== 'video') return ''
    const mode = getVideoEffectiveMode(node)
    const imageCount = getVideoReferenceItems(node).length
    if (isOmniReferenceVideo(node)) {
      const unfinished = options.getEdges().some(edge => {
        if (edge.target !== node.id || !['audio_url', 'video_url'].includes(edge.targetInput)) return false
        const source = options.getNodes().find(item => item.id === edge.source)
        return !source || source.status === 'uploading' || source.data?.uploadPending || !isStableMediaUrl(getNodeOutputUrl(source))
      })
      const mentions = options.resolveMentionAssets(node)
      if (unfinished
        || getEffectiveAudioInputUrls(node, mentions.audios?.map(item => item.url), 'selection').some(url => !isStableMediaUrl(url))
        || getEffectiveVideoInputUrls(node, mentions.videos.map(item => item.url), 'selection').some(url => !isStableMediaUrl(url))) {
        return '请等待参考音视频上传或生成完成，或断开未就绪的连线'
      }
    }
    const { images, sources } = videoImageInputs(node, imageCount)
    if (images && !getSupportedModes(node).includes(mode)) {
      return '当前模型不支持这些参考素材，请更换模型或断开参考图连线'
    }
    if (sources.some(source => !source || source.status === 'uploading' || !isStableMediaUrl(getNodeOutputUrl(source)))) {
      return '请等待参考图上传或生成完成，或断开未就绪的参考图连线'
    }
    const videos = getEffectiveVideoInputUrls(
      node
    )
    if (mode === 'first_frame' && imageCount < 1) {
      return '图生视频需要至少一张已上传或已生成完成的首帧图片'
    }
    if (mode === 'first_last' && imageCount < 2) {
      return '首尾帧模式需要两张已上传或已生成完成的图片'
    }
    if (mode !== 'video_edit' && mode !== 'video_extend') return ''
    if (!videos.length) {
      return `${mode === 'video_extend' ? '视频延长' : '视频编辑'}需要一个已上传或已生成完成的来源视频`
    }
    if (videos.length > 1) {
      return `${mode === 'video_extend' ? '视频延长' : '视频编辑'}一次只能处理一个来源视频，请移除多余连接`
    }
    if (
      String(node.config.model || '')
      === 'HappyHorse Video Edit'
      && getVideoReferenceItems(node).length > 5
    ) {
      return 'HappyHorse 视频编辑最多支持 5 张参考图片'
    }
    if (
      modelCodeForUiValue(
        String(node.config.model || '')
      ) === 'wan2-2-animate-mix'
      && getVideoReferenceItems(node).length !== 1
    ) {
      return 'Wan 2.2 Animate Mix 需要 1 张人物参考图和 1 段参考视频'
    }
    return ''
  }

  const getVideoModeOptions = (
    node: CanvasNode
  ) => {
    const refs = getVideoReferenceItems(node)
    if (isHappyHorseNode(node)) {
      return videoReferenceModes
        .filter(
          (item) => item.value !== 'first_last'
        )
        .map((item) => ({
          ...item,
          disabled: !isVideoGenerationModeSupported(node, item.value) || (
            item.value === 'first_frame'
            && refs.length >= 2
          )
        }))
    }
    if (refs.length > 2) {
      return videoReferenceModes.filter(
        (item) => (
          item.value === 'omni_reference'
        )
      ).map((item) => ({
        ...item,
        disabled: !isVideoGenerationModeSupported(node, item.value)
      }))
    }
    return videoReferenceModes.map((item) => ({
      ...item,
      disabled: !isVideoGenerationModeSupported(node, item.value)
    }))
  }

  const canSwapVideoReferenceFrames = (
    node: CanvasNode
  ) => (
    getVideoReferenceItems(node).length === 2
    && getVideoEffectiveMode(node)
    === 'first_last'
  )

  const swapVideoReferenceFrames = (
    node: CanvasNode
  ) => {
    const edges = options.getEdges()
    const incoming = edges.filter((edge) => {
      if (
        edge.target !== node.id
        || edge.targetInput !== 'reference_images'
      ) return false
      return options.getNodes().find(
        (item) => item.id === edge.source
      )?.type === 'image'
    })
    if (incoming.length !== 2) return
    const firstIndex = edges.findIndex(
      (edge) => edge.id === incoming[0].id
    )
    const secondIndex = edges.findIndex(
      (edge) => edge.id === incoming[1].id
    )
    if (firstIndex < 0 || secondIndex < 0) {
      return
    }
    const nextEdges = [...edges]
    ;[
      nextEdges[firstIndex],
      nextEdges[secondIndex]
    ] = [
      nextEdges[secondIndex],
      nextEdges[firstIndex]
    ]
    options.setEdges(nextEdges)
    options.propagateDataToNode(node.id)
  }

  const buildVideoReferencePayload = (
    node: CanvasNode
  ) => {
    const refs = getVideoReferenceItems(node)
    const mode = getVideoEffectiveMode(node)
    const modeRefs = mode === 'text_to_video'
      ? []
      : mode === 'first_frame'
      ? refs.slice(0, 1)
      : mode === 'first_last'
        ? refs.slice(0, 2)
        // Preserve every chosen reference. The request validator must reject
        // overflow rather than silently generating with fewer pictures.
        : refs
    const stableRefs = modeRefs
      .filter((item) => isStableMediaUrl(item.url))
      .map((item, index) => ({
        ...item,
        role: mode === 'first_frame'
          ? 'first_frame'
          : mode === 'first_last'
            ? (
                index === 0
                  ? 'first_frame'
                  : 'last_frame'
              )
            : 'reference_image'
      }))
    const audioUrls = isOmniReferenceVideo(node)
      || (mode === 'video_edit' && isHubModel(node.config.model))
      ? getEffectiveAudioInputUrls(node, options.resolveMentionAssets(node).audios?.map(item => item.url))
      : undefined
    return {
      ...(audioUrls ? { audio_urls: audioUrls, audio_url: audioUrls[0] } : {}),
      reference_images: stableRefs.map(
        (item) => item.url
      ),
      reference_image_roles: stableRefs.map(
        (item) => ({
          url: item.url,
          role: item.role
        })
      ),
      generation_mode: mode,
      image_mode: mode
    }
  }

  return {
    isOmniReferenceVideo,
    getEffectiveAudioInputUrls,
    isHappyHorseNode,
    getDefaultVideoModeForRefCount,
    getVideoModeForReferenceCount,
    normalizeArkAssetUri,
    isAssetReferenceUrl,
    getArkVirtualHumanAsset,
    getReferencePreviewUrl,
    isArkSeedanceModel,
    getPortraitProviderCode,
    supportsRealPortraitMode,
    isVideoEditNode,
    getArkPortraitMode,
    getConfiguredArkPortraitAssetIds,
    setSelectedArkPortraitAssetIds,
    isArkPortraitAssetSelected,
    getSelectedArkVirtualHumanAssetUrl,
    getSelectedArkVirtualHumanAssetUrls,
    getSelectedArkVirtualHumanAsset,
    getSelectedArkVirtualHumanAssets,
    getVirtualHumanAssetConfigError,
    getVideoEditConfigError,
    getVideoReferenceItems,
    getPromptReferenceItems,
    getVideoInputReferenceItems,
    getCanvasPromptReferenceItems,
    getCanvasPromptReferenceSummary,
    getEffectiveVideoInputUrls,
    videoModeForReferenceCount,
    getVideoEffectiveMode,
    ensureCompatibleVideoReferenceMode,
    getVideoReferenceModeText,
    getVideoModeOptions,
    getVideoGenerationModeOptions,
    isVideoGenerationModeSupported,
    canSwapVideoReferenceFrames,
    swapVideoReferenceFrames,
    buildVideoReferencePayload
  }
}
