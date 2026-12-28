import { computed, nextTick, type Ref } from 'vue'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import { modelCapabilities } from '../../../entities/generation-model/model/catalog.ts'
import { authFetch, hasAuthSession } from '../../../shared/api/auth'
import { readApiResponse } from '../api/read-api-response'
import { portraitMentionNodeId } from './canvas-session'
import { canvasImageContentUrl, getNodeOutputUrl } from './media-presentation'
import type { createCanvasModelCatalog } from './model-catalog-controller'
import { normalizeArkPortraitAsset, type ArkPortraitMode, type ArkVirtualHumanAsset } from './portrait-assets'
import type { createCanvasReferenceResolver } from './reference-resolver'

type ModelCatalog = ReturnType<typeof createCanvasModelCatalog>
type ReferenceResolver = ReturnType<typeof createCanvasReferenceResolver>
type PortraitProviderCode = 'volcengine' | 'ecloud' | 'oasis' | 'rayix'

const portraitApi = '/api/ark-portrait-assets'
const portraitProviders = ['volcengine', 'ecloud', 'oasis', 'rayix'] as const

async function getPortraitRecord(recordId: number, providerCode: PortraitProviderCode) {
  const response = await authFetch(`${portraitApi}/${recordId}?provider_code=${providerCode}&refresh=true`)
  const result = await readApiResponse(response)
  if (!response.ok || result.code !== 200 || result.success === false) {
    throw new Error(result.message || result.detail || '查询人像处理状态失败')
  }
  if (result.data?.id !== recordId || result.data.provider_code !== providerCode) {
    throw new Error('所选人像资产与当前Seedance平台不匹配，请重新选择')
  }
  return result.data
}

async function listPortraits(providerCode: PortraitProviderCode, refresh: boolean) {
  const assets: ArkVirtualHumanAsset[] = []
  let offset = 0
  let warning = ''
  while (true) {
    const query = new URLSearchParams({ provider_code: providerCode, offset: String(offset), limit: '100' })
    if (!refresh) query.set('status', 'ACTIVE')
    const response = await authFetch(`${portraitApi}?${query}`)
    const result = await readApiResponse(response)
    if (!response.ok || result.code !== 200 || result.success === false || !Array.isArray(result.data?.items)) {
      throw new Error(result.message || result.detail || `${providerCode}人像资产同步失败`)
    }
    const { items, total } = result.data
    for (let row of items) {
      if (row?.provider_code !== providerCode || !Number.isSafeInteger(row.id) || row.id < 1) continue
      if (refresh && ['UPLOADING', 'PROCESSING'].includes(row.status)) {
        try {
          row = await getPortraitRecord(row.id, providerCode)
        } catch (error) {
          warning = error instanceof Error ? error.message : '查询人像处理状态失败'
          continue
        }
      }
      if (row.status !== 'ACTIVE') continue
      const asset = normalizeArkPortraitAsset(row)
      if (asset) assets.push(asset)
    }
    offset += items.length
    if (!items.length || !Number.isSafeInteger(total) || offset >= total) break
  }
  return { assets, warning }
}

// Seedance portrait assets: provider sync, uploads, and the per-node
// portrait library picker.

export const createCanvasPortraitAssets = (
  options: Pick<ModelCatalog, 'enabledModels'>
    & Pick<ReferenceResolver, 'getArkPortraitMode' | 'getPortraitProviderCode' | 'buildVideoReferencePayload' | 'setSelectedArkPortraitAssetIds' | 'getConfiguredArkPortraitAssetIds' | 'getVideoReferenceItems' | 'supportsRealPortraitMode' | 'getArkVirtualHumanAsset' | 'isArkPortraitAssetSelected'>
    & {
      nodes: Ref<CanvasNode[]>
      arkVirtualHumanAssets: Ref<ArkVirtualHumanAsset[]>
      arkPortraitAssetState: Ref<{
        loading: boolean
        configured: boolean
        projectName: string
        region: string
        manualCount: number
        remoteCount: number
        warning: string
        providerWarnings: Partial<Record<PortraitProviderCode, string>>
      }>
      arkPortraitUploadState: Ref<{
        uploading: boolean
        error: string
        status: string
        providerCode: PortraitProviderCode
        targetNodeId: string
      }>
      arkPortraitFileInputRef: Ref<HTMLInputElement | undefined>
      portraitLibrary: Ref<{
        visible: boolean
        targetNodeId: string
        query: string
        source: 'all' | 'cloud' | 'manual'
      }>
      portraitUploadPickingTargetId: Ref<string>
      referencePickingTargetId: Ref<string>
      removeImageMentionFromPrompt: (target: CanvasNode, sourceNodeId: string) => void
      saveCanvasState: () => void
      scheduleRemoteSave: () => void
      notify: (message: string) => void
    }
) => {
  const {
    enabledModels,
    getArkPortraitMode,
    getPortraitProviderCode,
    buildVideoReferencePayload,
    setSelectedArkPortraitAssetIds,
    getConfiguredArkPortraitAssetIds,
    getVideoReferenceItems,
    supportsRealPortraitMode,
    getArkVirtualHumanAsset,
    isArkPortraitAssetSelected,
    nodes,
    arkVirtualHumanAssets,
    arkPortraitAssetState,
    arkPortraitUploadState,
    arkPortraitFileInputRef,
    portraitLibrary,
    portraitUploadPickingTargetId,
    referencePickingTargetId,
    removeImageMentionFromPrompt,
    saveCanvasState,
    scheduleRemoteSave,
    notify
  } = options

  let syncVersion = 0
  const loadArkPortraitAssets = async (refresh = false) => {
    const version = ++syncVersion
    if (!hasAuthSession()) {
      arkVirtualHumanAssets.value = []
      arkPortraitAssetState.value.loading = false
      return
    }
    arkPortraitAssetState.value.loading = true
    const results = await Promise.allSettled(portraitProviders.map(provider => listPortraits(provider, refresh)))
    if (version !== syncVersion) return
    if (!hasAuthSession()) {
      arkVirtualHumanAssets.value = []
      arkPortraitAssetState.value.loading = false
      return
    }
    const assets = new Map<string, ArkVirtualHumanAsset>()
    const providerWarnings: Partial<Record<PortraitProviderCode, string>> = {}
    let succeeded = false
    results.forEach((result, index) => {
      const provider = portraitProviders[index]!
      if (result.status === 'rejected') {
        providerWarnings[provider] = result.reason?.message || '人像资产同步失败'
        return
      }
      succeeded = true
      if (result.value.warning) providerWarnings[provider] = result.value.warning
      for (const asset of result.value.assets) assets.set(`${provider}:${asset.id}`, asset)
    })
    if (succeeded) arkVirtualHumanAssets.value = [...assets.values()]
    arkPortraitAssetState.value = {
      loading: false,
      configured: succeeded,
      projectName: 'Seedance 2.0',
      region: '',
      manualCount: 0,
      remoteCount: arkVirtualHumanAssets.value.length,
      warning: [...new Set(Object.values(providerWarnings))].join('；'),
      providerWarnings
    }
  }

  const openArkPortraitUpload = (node: CanvasNode) => {
    if (getArkPortraitMode(node) !== 'virtual' || arkPortraitUploadState.value.uploading) return
    const providerCode = getPortraitProviderCode(node)
    if (!providerCode) return
    if (!canAddArkPortraitAsset(node)) return
    portraitUploadPickingTargetId.value = ''
    arkPortraitUploadState.value.providerCode = providerCode
    arkPortraitUploadState.value.targetNodeId = node.id
    arkPortraitUploadState.value.error = ''
    arkPortraitUploadState.value.status = ''
    if (arkPortraitFileInputRef.value) {
      arkPortraitFileInputRef.value.value = ''
    }
    arkPortraitFileInputRef.value?.click()
  }

  const pollArkPortraitAsset = async (recordId: number, providerCode: PortraitProviderCode) => {
    for (let attempt = 0; attempt < 90; attempt += 1) {
      const asset = await getPortraitRecord(recordId, providerCode)
      const status = String(asset.status || '').toUpperCase()
      if (status === 'ACTIVE') return asset
      if (['FAILED', 'DELETING', 'DELETED'].includes(status)) {
        throw new Error(asset.error_message || '虚拟人像处理失败，请更换图片后重试')
      }
      arkPortraitUploadState.value.status = status === 'UPLOADING'
        ? '正在上传人像素材…'
        : '供应商正在创建虚拟人像…'
      await new Promise((resolve) => window.setTimeout(resolve, 2000))
    }
    throw new Error('素材仍在处理中，请稍后点击“同步”查看结果')
  }

  const syncSelectedPortraitReference = (node: CanvasNode) => {
    const payload = buildVideoReferencePayload(node)
    node.inputs.generation_mode = payload.generation_mode
    node.inputs.reference_images = payload.reference_images
    node.inputs.reference_image_roles = payload.reference_image_roles
    saveCanvasState()
    scheduleRemoteSave()
  }

  const submitArkPortraitFile = async (
    file: File,
    targetNodeId = arkPortraitUploadState.value.targetNodeId,
    providerCode = arkPortraitUploadState.value.providerCode
  ) => {
    if (arkPortraitUploadState.value.uploading) return
    if (!['image/jpeg', 'image/png', 'image/webp', 'image/gif'].includes(file.type)) {
      arkPortraitUploadState.value.error = '虚拟人像素材仅支持JPG、PNG、WebP或GIF图片'
      return
    }
    if (file.size > 20 * 1024 * 1024) {
      arkPortraitUploadState.value.error = '人像图片不能超过 20MB'
      return
    }
    arkPortraitUploadState.value.uploading = true
    arkPortraitUploadState.value.error = ''
    arkPortraitUploadState.value.status = '正在上传人像素材…'
    try {
      const displayName = file.name.replace(/\.[^.]+$/, '').trim() || '虚拟人像'
      const form = new FormData()
      form.append('file', file)
      form.append('display_name', displayName.slice(0, 100))
      form.append('provider_code', providerCode)
      const response = await authFetch(`${portraitApi}/upload`, {
        method: 'POST',
        body: form
      })
      const result = await readApiResponse(response)
      if (!response.ok || result.code !== 200 || result.success === false) {
        throw new Error(result.message || result.detail || '人像上传失败')
      }
      const recordId = result.data?.id
      if (!Number.isSafeInteger(recordId) || recordId <= 0 || result.data.provider_code !== providerCode) {
        throw new Error('人像上传响应缺少有效记录 ID')
      }
      const activeAsset = await pollArkPortraitAsset(recordId, providerCode)
      const normalized = normalizeArkPortraitAsset(activeAsset)
      if (!normalized) throw new Error('虚拟人像处理失败，请更换图片后重试')
      await loadArkPortraitAssets(false)
      if (!hasAuthSession()) return
      const index = arkVirtualHumanAssets.value.findIndex(asset => asset.id === normalized.id && asset.providerCode === providerCode)
      if (index < 0) arkVirtualHumanAssets.value.push(normalized)
      else arkVirtualHumanAssets.value[index] = normalized
      const targetNode = nodes.value.find((node) => node.id === targetNodeId)
      const assetId = normalized.id
      let automaticallySelected = false
      if (
        targetNode
        && assetId
        && getPortraitProviderCode(targetNode) === providerCode
        && canAddArkPortraitAsset(targetNode)
      ) {
        targetNode.config.ark_portrait_mode = 'virtual'
        setSelectedArkPortraitAssetIds(targetNode, [
          ...getConfiguredArkPortraitAssetIds(targetNode),
          assetId
        ])
        syncSelectedPortraitReference(targetNode)
        automaticallySelected = true
      }
      arkPortraitUploadState.value.status = automaticallySelected
        ? '虚拟人像已创建并自动选中'
        : '虚拟人像已创建；当前节点模型已变化，请同步后手动选择'
    } catch (error: any) {
      arkPortraitUploadState.value.error = error?.message || '人像上传失败'
      arkPortraitUploadState.value.status = ''
    } finally {
      arkPortraitUploadState.value.uploading = false
    }
  }

  const uploadArkPortraitAsset = async (event: Event) => {
    const input = event.target as HTMLInputElement
    const file = input.files?.[0]
    input.value = ''
    if (!file) return
    await submitArkPortraitFile(file)
  }

  const openCanvasPortraitUpload = (node: CanvasNode) => {
    if (getArkPortraitMode(node) !== 'virtual' || arkPortraitUploadState.value.uploading) return
    const providerCode = getPortraitProviderCode(node)
    if (!providerCode) return
    arkPortraitUploadState.value.providerCode = providerCode
    arkPortraitUploadState.value.targetNodeId = node.id
    arkPortraitUploadState.value.error = ''
    portraitUploadPickingTargetId.value = portraitUploadPickingTargetId.value === node.id
      ? ''
      : node.id
    referencePickingTargetId.value = ''
  }

  const isPortraitUploadPickCandidate = (node: CanvasNode) => Boolean(
    portraitUploadPickingTargetId.value
    && node.type === 'image'
    && node.id !== portraitUploadPickingTargetId.value
    && getNodeOutputUrl(node)
    && node.status !== 'uploading'
  )

  const addCanvasImageAsPortrait = async (sourceNodeId: string) => {
    const targetNodeId = portraitUploadPickingTargetId.value
    const source = nodes.value.find((node) => node.id === sourceNodeId)
    if (!source || !isPortraitUploadPickCandidate(source)) return
    portraitUploadPickingTargetId.value = ''
    try {
      const response = await authFetch(
        canvasImageContentUrl(getNodeOutputUrl(source))
      )
      if (!response.ok) throw new Error('读取画布图片失败')
      const blob = await response.blob()
      const mimeType = String(blob.type || '').toLowerCase()
      const extension = mimeType === 'image/png'
        ? 'png'
        : mimeType === 'image/webp'
          ? 'webp'
          : mimeType === 'image/jpeg'
            ? 'jpg'
            : ''
      if (!extension) throw new Error('画布图片不是可上传的 JPG、PNG 或 WebP 格式')
      const baseName = String(source.data?.fileName || source.name || 'canvas-portrait')
        .replace(/\.[^.]+$/, '')
        .replace(/[^\w\u4e00-\u9fff-]+/g, '-')
        .slice(0, 64) || 'canvas-portrait'
      const file = new File([blob], `${baseName}.${extension}`, { type: mimeType })
      await submitArkPortraitFile(file, targetNodeId)
    } catch (error: any) {
      arkPortraitUploadState.value.error = error?.message || '从画布上传人像失败'
    }
  }

  const deleteArkPortraitAsset = async (
    node: CanvasNode,
    asset: ArkVirtualHumanAsset
  ) => {
    if (!asset?.removable || !asset.recordId || !Number.isSafeInteger(asset.recordId) || asset.recordId <= 0) return
    if (!window.confirm(`确认移除本地资产「${asset.name}」？`)) return
    try {
      const response = await authFetch(`${portraitApi}/${asset.recordId}`, { method: 'DELETE' })
      const result = await readApiResponse(response)
      if (!response.ok || result.code !== 200 || result.success === false || result.data?.deleted !== true || result.data.id !== asset.recordId) {
        throw new Error(result.message || result.detail || '资产移除失败')
      }
      arkVirtualHumanAssets.value = arkVirtualHumanAssets.value.filter(item => item.recordId !== asset.recordId)
      setSelectedArkPortraitAssetIds(
        node,
        getConfiguredArkPortraitAssetIds(node).filter(
          (assetId) => assetId !== asset.id
        )
      )
      removeImageMentionFromPrompt(
        node,
        portraitMentionNodeId(asset.id)
      )
      syncSelectedPortraitReference(node)
      await loadArkPortraitAssets(false)
    } catch (error: any) {
      notify(error?.message || '资产移除失败')
    }
  }

  const getArkPortraitAssetStatusText = (node: CanvasNode) => {
    const state = arkPortraitAssetState.value
    if (state.loading) return '正在同步 Seedance 2.0 人像资产…'
    const providerCode = getPortraitProviderCode(node)
    const availableCount = getArkPortraitAssetsForMode(node).length
    const providerWarning = providerCode
      ? state.providerWarnings[providerCode]
      : ''
    if (providerWarning && !availableCount) {
      return `当前平台同步未完成：${providerWarning}`
    }
    return `当前平台已同步 ${availableCount} 个可用人像${providerWarning ? `；${providerWarning}` : ''}`
  }

  const getArkPortraitModeLabel = (node: CanvasNode) =>
    getArkPortraitMode(node) === 'real' ? '真人' : '虚拟'

  const getArkPortraitReferenceLimit = (node: CanvasNode) => {
    const configured = Number(
      modelCapabilities(enabledModels.value, String(node.config.model || ''))
        .max_reference_images
    )
    return Number.isInteger(configured) && configured > 0
      ? configured
      : 9
  }

  const canAddArkPortraitAsset = (node: CanvasNode) => {
    const limit = getArkPortraitReferenceLimit(node)
    if (getVideoReferenceItems(node).length < limit) return true
    notify(`当前模型最多支持 ${limit} 张参考图，请先移除一张后再添加人像`)
    return false
  }

  const selectArkPortraitMode = (node: CanvasNode, mode: ArkPortraitMode) => {
    if (mode === 'real' && !supportsRealPortraitMode(node)) return
    node.config.ark_portrait_mode = mode
    const previousIds = getConfiguredArkPortraitAssetIds(node)
    const providerCode = getPortraitProviderCode(node)
    const compatibleIds = mode === 'none'
      ? []
      : previousIds.filter((assetId) => {
          const asset = getArkVirtualHumanAsset(assetId, providerCode)
          return asset?.kind === mode && asset.providerCode === providerCode
        })
    const nextIds = mode === 'real'
      ? compatibleIds.slice(0, 1)
      : compatibleIds
    setSelectedArkPortraitAssetIds(node, nextIds)
    previousIds
      .filter((assetId) => !nextIds.includes(assetId))
      .forEach((assetId) => removeImageMentionFromPrompt(
        node,
        portraitMentionNodeId(assetId)
      ))
    syncSelectedPortraitReference(node)
    if (mode !== 'none') {
      void nextTick(() => openArkPortraitLibrary(node))
    }
  }

  const getArkPortraitAssetsForMode = (node: CanvasNode) => {
    const mode = getArkPortraitMode(node)
    if (mode === 'none') return []
    const providerCode = getPortraitProviderCode(node)
    return arkVirtualHumanAssets.value.filter((asset) => (
      asset.kind === mode
      && asset.providerCode === providerCode
    ))
  }

  const getArkPortraitAssetSourceLabel = (asset: ArkVirtualHumanAsset) => {
    if (asset.authorizationType === 'delegated') return '授权使用'
    if (asset.providerCode === 'rayix') return 'Rayix 云端'
    if (asset.providerCode === 'ecloud') return '移动云'
    if (asset.providerCode === 'oasis') return 'Oasis 云端'
    if (asset.source === 'volcengine') return '火山云端'
    return '本地登记'
  }

  const portraitLibraryTargetNode = computed(() => (
    nodes.value.find((node) => node.id === portraitLibrary.value.targetNodeId)
  ))

  const portraitLibraryAllAssets = computed(() => {
    const node = portraitLibraryTargetNode.value
    return node ? getArkPortraitAssetsForMode(node) : []
  })

  const filteredPortraitLibraryAssets = computed(() => {
    const node = portraitLibraryTargetNode.value
    if (!node) return []
    const query = portraitLibrary.value.query.trim().toLocaleLowerCase()
    return portraitLibraryAllAssets.value
      .filter((asset) => {
        if (portraitLibrary.value.source === 'manual' && asset.source !== 'manual') return false
        if (portraitLibrary.value.source === 'cloud' && asset.source === 'manual') return false
        if (!query) return true
        return [
          asset.name,
          asset.id,
          asset.groupId,
          asset.projectName,
          getArkPortraitAssetSourceLabel(asset)
        ].some((value) => String(value || '').toLocaleLowerCase().includes(query))
      })
      .sort((left, right) => {
        const leftSelected = Number(isArkPortraitAssetSelected(node, left.id))
        const rightSelected = Number(isArkPortraitAssetSelected(node, right.id))
        if (leftSelected !== rightSelected) return rightSelected - leftSelected
        return String(right.updatedAt || right.createdAt || '').localeCompare(
          String(left.updatedAt || left.createdAt || '')
        ) || left.name.localeCompare(right.name, 'zh-CN')
      })
  })

  const openArkPortraitLibrary = (node: CanvasNode) => {
    if (getArkPortraitMode(node) === 'none') return
    portraitLibrary.value.visible = true
    portraitLibrary.value.targetNodeId = node.id
    portraitLibrary.value.query = ''
    portraitLibrary.value.source = 'all'
    if (!getArkPortraitAssetsForMode(node).length) void loadArkPortraitAssets()
  }

  const closeArkPortraitLibrary = () => {
    portraitLibrary.value.visible = false
    portraitLibrary.value.targetNodeId = ''
    portraitLibrary.value.query = ''
  }

  const selectArkPortraitAsset = (node: CanvasNode, asset: ArkVirtualHumanAsset) => {
    node.config.ark_portrait_mode = asset.kind
    const providerCode = getPortraitProviderCode(node)
    const selectedIds = getConfiguredArkPortraitAssetIds(node).filter((assetId) => {
      const selectedAsset = getArkVirtualHumanAsset(assetId, providerCode)
      return selectedAsset?.kind === asset.kind && selectedAsset.providerCode === providerCode
    })
    const isSelected = selectedIds.includes(asset.id)
    const nextIds = asset.kind === 'real'
      ? (isSelected ? [] : [asset.id])
      : isSelected
        ? selectedIds.filter((assetId) => assetId !== asset.id)
        : [...selectedIds, asset.id]
    setSelectedArkPortraitAssetIds(node, nextIds)
    if (isSelected) {
      removeImageMentionFromPrompt(
        node,
        portraitMentionNodeId(asset.id)
      )
    }
    syncSelectedPortraitReference(node)
  }

  return {
    loadArkPortraitAssets,
    openArkPortraitUpload,
    uploadArkPortraitAsset,
    openCanvasPortraitUpload,
    isPortraitUploadPickCandidate,
    addCanvasImageAsPortrait,
    deleteArkPortraitAsset,
    getArkPortraitAssetStatusText,
    getArkPortraitModeLabel,
    selectArkPortraitMode,
    getArkPortraitAssetsForMode,
    getArkPortraitAssetSourceLabel,
    portraitLibraryTargetNode,
    portraitLibraryAllAssets,
    filteredPortraitLibraryAssets,
    openArkPortraitLibrary,
    closeArkPortraitLibrary,
    selectArkPortraitAsset
  }
}
