/** Asset browsing owns pagination, stale-response protection and authenticated previews. */
import { computed, ref } from 'vue'
import { previewRatio } from './media-presentation.ts'
import { normalizeAssetLibraryItem } from './asset-library-model.ts'
import type { AssetLibraryItem, AssetLibraryView, AssetLibrarySource, AssetLibrarySort } from './asset-library-model.ts'
import { readApiResponse } from '../api/read-api-response.ts'

type AssetLibraryDependencies = {
  authFetch: typeof globalThis.fetch
  hasAuthSession: () => boolean
  ensureAuthSession: () => Promise<unknown>
  notify: (message: string) => void
}

export const createCanvasAssetLibrary = ({ authFetch, hasAuthSession, ensureAuthSession, notify }: AssetLibraryDependencies) => {
  const assetLibrary = ref<{
    visible: boolean
    loading: boolean
    loadingMore: boolean
    error: string
    targetNodeId: string
    kind: 'all' | 'image' | 'video' | 'audio'
    records: AssetLibraryItem[]
    page: number
    pageSize: number
    total: number
  }>({ visible: false, loading: false, loadingMore: false, error: '', targetNodeId: '', kind: 'all', records: [], page: 0, pageSize: 36, total: 0 })
  const assetLibraryQuery = ref('')
  const assetLibrarySource = ref<AssetLibrarySource>('all')
  const assetLibrarySort = ref<AssetLibrarySort>('newest')
  const assetLibraryView = ref<AssetLibraryView>('grid')
  const assetLibraryPreview = ref<AssetLibraryItem | null>(null)
  const assetLibraryPreviewUrl = ref('')
  const assetLibraryPreviewLoading = ref(false)
  const assetLibraryPreviewError = ref('')
  const assetLibraryPreviewRatio = computed(() => {
    const asset = assetLibraryPreview.value
    if (!asset) return '—'
    const fallback = asset.aspectRatio
      ? previewRatio(asset.aspectRatio * 10_000, 10_000)
      : ''
    return previewRatio(
      Number(asset.width || 0),
      Number(asset.height || 0),
      fallback
    )
  })
  const filteredAssetLibraryRecords = computed(() => {
    const keyword = assetLibraryQuery.value.trim().toLocaleLowerCase()
    const records = assetLibrary.value.records.filter((asset) => (
      (assetLibrarySource.value === 'all' || asset.source === assetLibrarySource.value)
      && (!keyword || asset.name.toLocaleLowerCase().includes(keyword))
    ))
    return [...records].sort((left, right) => {
      if (assetLibrarySort.value === 'name') return left.name.localeCompare(right.name, 'zh-CN')
      const leftTime = Date.parse(left.created_at || '') || 0
      const rightTime = Date.parse(right.created_at || '') || 0
      return assetLibrarySort.value === 'oldest' ? leftTime - rightTime : rightTime - leftTime
    })
  })
  let assetLibraryRequestVersion = 0
  const closeAssetLibraryPreview = () => {
    assetLibraryPreview.value = null
    assetLibraryPreviewUrl.value = ''
    assetLibraryPreviewLoading.value = false
    assetLibraryPreviewError.value = ''
  }

  const previewAssetLibraryItem = (asset: AssetLibraryItem) => {
    assetLibraryPreview.value = asset
    assetLibraryPreviewUrl.value = asset.url
    assetLibraryPreviewLoading.value = asset.kind !== 'audio'
    assetLibraryPreviewError.value = ''
  }

  const syncAssetLibraryMediaMetadata = (
    asset: AssetLibraryItem,
    event: Event,
    originalMedia = false
  ) => {
    const media = event.currentTarget as HTMLImageElement | HTMLVideoElement | null
    if (!media) return
    const width = media instanceof HTMLVideoElement
      ? media.videoWidth
      : media.naturalWidth
    const height = media instanceof HTMLVideoElement
      ? media.videoHeight
      : media.naturalHeight
    if (width > 0 && height > 0) {
      asset.aspectRatio = width / height
      if (originalMedia) {
        asset.width = width
        asset.height = height
      }
    }
    if (
      media instanceof HTMLVideoElement
      && Number.isFinite(media.duration)
      && media.duration > 0
    ) {
      asset.duration = media.duration
    }
    if (originalMedia) assetLibraryPreviewLoading.value = false
  }

  const handleAssetThumbnailLoaded = (
    asset: AssetLibraryItem,
    event: Event
  ) => {
    asset.previewUnavailable = false
    syncAssetLibraryMediaMetadata(asset, event)
  }

  const handleAssetThumbnailError = async (
    asset: AssetLibraryItem,
    event: Event
  ) => {
    const image = event.currentTarget as HTMLImageElement | null
    if (!image) return
    if (
      image.dataset.originalFallback !== '1'
      && asset.thumbnailUrl !== asset.url
    ) {
      image.dataset.originalFallback = '1'
      image.src = asset.url
      return
    }
    if (image.dataset.authRetry !== '1' && hasAuthSession()) {
      image.dataset.authRetry = '1'
      try {
        await ensureAuthSession()
        const separator = asset.url.includes('?') ? '&' : '?'
        image.src = `${asset.url}${separator}session_retry=${Date.now()}`
        return
      } catch {
        // Show the explicit fallback below when refresh also fails.
      }
    }
    asset.previewUnavailable = true
  }

  const handleAssetPreviewError = async () => {
    const asset = assetLibraryPreview.value
    if (!asset) return
    if (
      !assetLibraryPreviewUrl.value.includes('session_retry=')
      && hasAuthSession()
    ) {
      try {
        await ensureAuthSession()
        const separator = asset.url.includes('?') ? '&' : '?'
        assetLibraryPreviewUrl.value = `${asset.url}${separator}session_retry=${Date.now()}`
        return
      } catch {
        // Continue to the user-facing error.
      }
    }
    assetLibraryPreviewLoading.value = false
    assetLibraryPreviewError.value = '素材暂时无法预览，请稍后重试'
  }

  const loadAssetLibrary = async (reset = true) => {
    if (
      !reset
      && (
        assetLibrary.value.loading
        || assetLibrary.value.loadingMore
        || assetLibrary.value.page * assetLibrary.value.pageSize >= assetLibrary.value.total
      )
    ) return
    const requestVersion = ++assetLibraryRequestVersion
    const controller = new AbortController()
    const timeout = window.setTimeout(
      () => controller.abort(),
      // Authentication and the asset query both have bounded database
      // reconnect retries. Keep the client alive long enough for those
      // retries to finish instead of turning a recovered request into a
      // misleading "asset library timeout" error.
      35_000
    )
    if (reset) {
      assetLibrary.value.loading = true
      assetLibrary.value.error = ''
      assetLibrary.value.page = 0
      assetLibrary.value.total = 0
      assetLibrary.value.records = []
    } else {
      assetLibrary.value.loadingMore = true
    }
    try {
      const token = hasAuthSession()
      if (!token) throw new Error('请先登录后使用资产库')
      const page = reset ? 1 : assetLibrary.value.page + 1
      const selectedKind = assetLibrary.value.kind
      const query = new URLSearchParams({ kind: selectedKind, page: String(page), page_size: String(assetLibrary.value.pageSize) })
      const response = await authFetch(
        `/api/assets/library?${query.toString()}`,
        { signal: controller.signal }
      )
      const data = await readApiResponse(response)
      if (!response.ok || data.code !== 200) throw new Error(data.message || '资产库加载失败')
      if (requestVersion !== assetLibraryRequestVersion || selectedKind !== assetLibrary.value.kind) return
      const incoming: AssetLibraryItem[] = (Array.isArray(data.data?.records) ? data.data.records : [])
        .map(normalizeAssetLibraryItem)
        .filter((item: AssetLibraryItem | null): item is AssetLibraryItem => Boolean(item))
      const merged = new Map((reset ? [] : assetLibrary.value.records).map((item) => [item.id, item]))
      incoming.forEach((item) => merged.set(item.id, item))
      assetLibrary.value.records = [...merged.values()]
      assetLibrary.value.error = ''
      assetLibrary.value.page = page
      assetLibrary.value.total = Math.max(Number(data.data?.total || 0), assetLibrary.value.records.length)
    } catch (error: any) {
      if (requestVersion !== assetLibraryRequestVersion) return
      if (reset) assetLibrary.value.records = []
      const message = controller.signal.aborted
        ? '资产库响应超时，请稍后重试'
        : error.message || '资产库加载失败'
      assetLibrary.value.error = message
      notify(message)
    } finally {
      window.clearTimeout(timeout)
      if (requestVersion === assetLibraryRequestVersion) {
        assetLibrary.value.loading = false
        assetLibrary.value.loadingMore = false
      }
    }
  }

  const loadMoreAssetLibrary = () => loadAssetLibrary(false)


  return {
    assetLibrary,
    assetLibraryQuery,
    assetLibrarySource,
    assetLibrarySort,
    assetLibraryView,
    assetLibraryPreview,
    assetLibraryPreviewUrl,
    assetLibraryPreviewLoading,
    assetLibraryPreviewError,
    assetLibraryPreviewRatio,
    filteredAssetLibraryRecords,
    closeAssetLibraryPreview,
    previewAssetLibraryItem,
    syncAssetLibraryMediaMetadata,
    handleAssetThumbnailLoaded,
    handleAssetThumbnailError,
    handleAssetPreviewError,
    loadAssetLibrary,
    loadMoreAssetLibrary
  }
}
