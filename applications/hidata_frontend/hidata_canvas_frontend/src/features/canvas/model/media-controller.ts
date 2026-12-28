import {
  computed,
  ref
} from 'vue'
import {
  authFetch,
  hasAuthSession
} from '../../../shared/api/auth'
import type {
  CanvasNode
} from '../../../entities/canvas/model/types'
import { describeImageProcessing, getImageProcessingInfo } from './image-processing'
import { downloadFailureMessage } from './action-notice'
import {
  canvasMediaThumbnailUrl,
  downloadPickerOptions,
  getNodeOutputUrl,
  mediaFileName
} from './media-presentation'

export type MediaPreviewState = {
  visible: boolean
  nodeId: string
  type: 'image' | 'video'
  url: string
  poster: string
  title: string
  muted: boolean
  prompt: string
  model: string
  width: number
  height: number
  aspectRatio: number
  ratio: string
  fileSize: number
  createdAt: string
  creator: string
  isComposite: boolean
  sourceCount: number
  processingLabel: string
  processingKind: string
  specializedModel: string
}

export type MediaDownloadState = {
  active: boolean
  nodeId: string
  filename: string
  phase: 'choosing' | 'downloading' | 'saving'
  loaded: number
  total: number
  percent: number
}

export type MediaDownloadItem = {
  node?: CanvasNode
  url: string
  name: string
}

type MediaControllerOptions = {
  getNodes: () => CanvasNode[]
  getCreatorName: () => string
  getPreviewPrompt: (node: CanvasNode) => string
  getModelDisplayName?: (value: string) => string
  isComposite: (node: CanvasNode) => boolean
  getCompositeSourceCount: (node: CanvasNode) => number
  notify: (message: string) => void
}

const readApiResponse = async (
  response: Response
) => {
  const text = await response.text()
  if (!text) return {}
  try {
    return JSON.parse(text)
  } catch {
    return {
      code: response.status,
      success: false,
      message: text.startsWith('Internal Server Error')
        ? '服务内部错误，请查看后端日志'
        : text
    }
  }
}

export const createCanvasMediaController = (
  options: MediaControllerOptions
) => {
  const mediaDownload = ref<MediaDownloadState>({
    active: false,
    nodeId: '',
    filename: '',
    phase: 'choosing',
    loaded: 0,
    total: 0,
    percent: 0
  })
  const mediaDownloadText = computed(() => {
    if (
      mediaDownload.value.phase === 'choosing'
    ) return '请选择下载位置'
    if (
      mediaDownload.value.phase === 'saving'
    ) return '正在保存文件'
    return mediaDownload.value.total > 0
      ? `下载中 ${mediaDownload.value.percent}%`
      : '下载中'
  })

  const mediaPreview = ref<MediaPreviewState>({
    visible: false,
    nodeId: '',
    type: 'image',
    url: '',
    poster: '',
    title: '',
    muted: false,
    prompt: '',
    model: '',
    width: 0,
    height: 0,
    aspectRatio: 0,
    ratio: '',
    fileSize: 0,
    createdAt: '',
    creator: '',
    isComposite: false,
    sourceCount: 0,
    processingLabel: '',
    processingKind: '',
    specializedModel: ''
  })
  const mediaPreviewVideoRef = ref<
    HTMLVideoElement | null
  >(null)
  const mediaPreviewVideoPlaying = ref(false)
  const mediaPreviewVideoCurrentTime = ref(0)
  const mediaPreviewVideoDuration = ref(0)
  const mediaPreviewViewport = ref({
    width: typeof window === 'undefined'
      ? 1440
      : window.innerWidth,
    height: typeof window === 'undefined'
      ? 900
      : window.innerHeight
  })

  const mediaPreviewAspectRatio = computed(() => {
    if (
      Number.isFinite(mediaPreview.value.aspectRatio)
      && mediaPreview.value.aspectRatio > 0
    ) {
      return mediaPreview.value.aspectRatio
    }
    if (
      mediaPreview.value.width > 0
      && mediaPreview.value.height > 0
    ) {
      return (
        mediaPreview.value.width
        / mediaPreview.value.height
      )
    }
    const [width, height] = (
      mediaPreview.value.ratio
      .split(/[:/]/)
      .map(Number)
    )
    return width > 0 && height > 0
      ? width / height
      : 16 / 9
  })
  const isImportedMediaPreview = computed(() => (
    [
      '上传图片',
      '上传资产',
      '生成资产'
    ].includes(
      mediaPreview.value.processingLabel
    )
  ))
  const mediaPreviewInfoTitle = computed(() => (
    mediaPreview.value.isComposite
      ? '合成信息'
      : isImportedMediaPreview.value
        ? '来源信息'
        : mediaPreview.value.processingLabel
          ? '处理信息'
          : '提示词'
  ))
  const mediaPreviewPrimaryLabel = computed(() => (
    mediaPreview.value.isComposite
    || (
      mediaPreview.value.processingLabel
      && !isImportedMediaPreview.value
    )
      ? '处理方式'
      : isImportedMediaPreview.value
        ? '来源'
        : '模型'
  ))
  const mediaPreviewDescription = computed(() => {
    if (mediaPreview.value.isComposite) {
      return (
        `由 ${mediaPreview.value.sourceCount} `
        + '个视频片段按顺序合成'
      )
    }
    if (isImportedMediaPreview.value) {
      return (
        mediaPreview.value.processingLabel
        === '生成资产'
      )
        ? '该图片来自资产库，模型信息以原始资产记录为准'
        : '该图片来自上传素材，未调用当前节点所显示的 AI 模型'
    }
    if (mediaPreview.value.processingLabel) {
      return describeImageProcessing({
        ...mediaPreview.value,
        specializedModel: options.getModelDisplayName?.(mediaPreview.value.specializedModel) || mediaPreview.value.specializedModel
      })
    }
    return mediaPreview.value.prompt || '暂无提示词'
  })
  const mediaPreviewDialogStyle = computed(() => {
    if (
      mediaPreviewViewport.value.width <= 900
    ) return undefined
    const maxDialogWidth = Math.min(
      1540,
      mediaPreviewViewport.value.width - 76
    )
    const maxDialogHeight = Math.min(
      900,
      mediaPreviewViewport.value.height - 76
    )
    const detailsWidth = 370
    const controlsHeight = (
      mediaPreview.value.type === 'video'
        ? 56
        : 0
    )
    const maxMediaWidth = Math.max(
      280,
      maxDialogWidth - detailsWidth
    )
    const maxMediaHeight = Math.max(
      240,
      maxDialogHeight - controlsHeight
    )
    const mediaWidth = Math.min(
      maxMediaWidth,
      maxMediaHeight
      * mediaPreviewAspectRatio.value
    )
    const mediaHeight = (
      mediaWidth
      / mediaPreviewAspectRatio.value
    )
    return {
      width: `${
        Math.round(mediaWidth + detailsWidth)
      }px`,
      height: `${
        Math.round(mediaHeight + controlsHeight)
      }px`
    }
  })

  const hydrateMediaPreviewFileSize = async (
    nodeId: string,
    url: string
  ) => {
    if (!url.startsWith('http')) return
    try {
      const response = await fetch(
        url,
        {
          method: 'HEAD',
          mode: 'cors'
        }
      )
      const size = Number(
        response.headers.get('content-length')
        || 0
      )
      if (
        response.ok
        && size > 0
        && mediaPreview.value.visible
        && mediaPreview.value.nodeId === nodeId
      ) {
        mediaPreview.value.fileSize = size
        const node = options.getNodes().find(
          (item) => item.id === nodeId
        )
        if (node) {
          node.data = {
            ...(node.data || {}),
            fileSize: size
          }
        }
      }
    } catch {
      // Some providers do not expose Content-Length through CORS.
    }
  }

  const openMediaPreview = (
    node: CanvasNode
  ) => {
    const url = getNodeOutputUrl(node)
    if (
      !url
      || (
        node.type !== 'image'
        && node.type !== 'video'
      )
    ) return
    mediaPreviewVideoPlaying.value = false
    mediaPreviewVideoCurrentTime.value = 0
    mediaPreviewVideoDuration.value = 0
    const isComposite = options.isComposite(node)
    mediaPreview.value = {
      ...getImageProcessingInfo(node),
      visible: true,
      nodeId: node.id,
      type: node.type,
      url,
      // Canvas video thumbnails are intentionally capped to a square card
      // preview. Reusing one as the enlarged <video> poster makes the paused
      // first paint look square until playback replaces it with a real frame.
      // Let preload="auto" paint the video's own first frame instead. Image
      // thumbnails preserve their source ratio and remain useful placeholders.
      poster: node.type === 'image'
        ? String(
            node.data?.previewUrl
            || node.data?.poster
            || node.outputs?.thumbnail_url
            || node.outputs?.thumbnailUrl
            || node.outputs?.cover_url
            || node.outputs?.coverUrl
            || node.outputs?.poster
            || canvasMediaThumbnailUrl(url)
          )
        : '',
      title: node.name || (
        node.type === 'image'
          ? 'Image'
          : 'Video'
      ),
      muted: false,
      prompt: options.getPreviewPrompt(node),
      model: String(
        node.config?.model
        || node.outputs?.model
        || '—'
      ),
      width: Number(
        node.data?.mediaWidth
        || node.outputs?.width
        || 0
      ),
      height: Number(
        node.data?.mediaHeight
        || node.outputs?.height
        || 0
      ),
      aspectRatio: Number(
        node.data?.mediaAspectRatio
        || 0
      ),
      ratio: String(
        node.config?.ratio
        || node.outputs?.ratio
        || ''
      ),
      fileSize: Number(
        node.data?.fileSize
        || node.outputs?.file_size
        || node.outputs?.size
        || 0
      ),
      createdAt: String(
        node.data?.createdAt
        || node.data?.generatedAt
        || node.data?.created_at
        || node.outputs?.created_at
        || ''
      ),
      creator: String(
        node.data?.creator
        || node.data?.createdBy
        || options.getCreatorName()
        || '—'
      ),
      isComposite,
      sourceCount: isComposite
        ? options.getCompositeSourceCount(node)
        : 0,
      processingLabel: String(
        node.data?.processingLabel
        || (
          node.data?.imageFeatureType === 'editor'
            ? '本地图片编辑'
            : ''
        )
        || (
          node.data?.imageFeatureType === 'upscale'
          && node.data?.upscaleFactor
            ? `本地 ${node.data.upscaleFactor}× 超分`
            : ''
        )
        || (
          node.data?.gridCutSourceId
            ? `${
                node.data?.gridCutRows || '—'
              }×${
                node.data?.gridCutColumns || '—'
              } 宫格切分`
            : ''
        )
        || (
          node.data?.assetSource === 'upload'
            ? '上传资产'
            : ''
        )
        || (
          node.data?.assetSource === 'generated'
            ? '生成资产'
            : ''
        )
        || (
          node.type === 'image'
          && node.data?.fileName
          && !node.taskId
            ? '上传图片'
            : ''
        )
      )
    }
    if (!mediaPreview.value.fileSize) {
      void hydrateMediaPreviewFileSize(
        node.id,
        url
      )
    }
  }

  const syncMediaPreviewMetadata = (
    event: Event
  ) => {
    const media = event.currentTarget as
      | HTMLImageElement
      | HTMLVideoElement
      | null
    if (!media) return
    const isVideo = (
      media instanceof HTMLVideoElement
    )
    const width = isVideo
      ? media.videoWidth
      : (media as HTMLImageElement).naturalWidth
    const height = isVideo
      ? media.videoHeight
      : (media as HTMLImageElement).naturalHeight
    if (!(width > 0 && height > 0)) return
    mediaPreview.value.width = width
    mediaPreview.value.height = height
    mediaPreview.value.aspectRatio = width / height
    if (isVideo) {
      const video = media as HTMLVideoElement
      mediaPreviewVideoDuration.value = (
        Number.isFinite(video.duration)
          ? video.duration
          : 0
      )
      // Do not reuse the square canvas thumbnail as the enlarged poster.
      // Seeking a fraction past zero makes Chromium/Safari decode and paint
      // the video's own first frame while the preview remains paused.
      if (
        video.currentTime === 0
        && mediaPreviewVideoDuration.value > 0
      ) {
        try {
          video.currentTime = Math.min(
            0.05,
            mediaPreviewVideoDuration.value / 2
          )
        } catch {
          // Some streaming sources are not seekable until more data arrives.
        }
      }
      mediaPreviewVideoCurrentTime.value = (
        video.currentTime || 0
      )
    }
    const node = options.getNodes().find(
      (item) => (
        item.id === mediaPreview.value.nodeId
      )
    )
    if (node) {
      const video = isVideo
        ? media as HTMLVideoElement
        : null
      node.data = {
        ...(node.data || {}),
        mediaWidth: width,
        mediaHeight: height,
        ...(
          video
          && Number.isFinite(video.duration)
            ? {
                mediaDuration: video.duration
              }
            : {}
        )
      }
    }
  }

  const closeMediaPreview = () => {
    mediaPreviewVideoRef.value?.pause()
    mediaPreviewVideoPlaying.value = false
    mediaPreviewVideoCurrentTime.value = 0
    mediaPreviewVideoDuration.value = 0
    mediaPreview.value.visible = false
    mediaPreview.value.url = ''
    mediaPreview.value.poster = ''
  }

  const toggleMediaPreviewVideo = async () => {
    const video = mediaPreviewVideoRef.value
    if (!video) return
    if (!video.paused && !video.ended) {
      video.pause()
      return
    }
    try {
      await video.play()
    } catch {
      options.notify(
        '视频暂时无法播放，请稍后重试'
      )
    }
  }

  const syncMediaPreviewVideoTime = (
    event: Event
  ) => {
    const video = event.currentTarget as
      HTMLVideoElement | null
    if (!video) return
    mediaPreviewVideoCurrentTime.value = (
      video.currentTime || 0
    )
    if (Number.isFinite(video.duration)) {
      mediaPreviewVideoDuration.value = (
        video.duration
      )
    }
  }

  const seekMediaPreviewVideo = (
    event: Event
  ) => {
    const video = mediaPreviewVideoRef.value
    const input = event.currentTarget as
      HTMLInputElement | null
    if (!video || !input) return
    const nextTime = Number(input.value)
    if (!Number.isFinite(nextTime)) return
    video.currentTime = nextTime
    mediaPreviewVideoCurrentTime.value = nextTime
  }

  const toggleMediaPreviewVideoMuted = () => {
    const video = mediaPreviewVideoRef.value
    mediaPreview.value.muted = (
      !mediaPreview.value.muted
    )
    if (video) {
      video.muted = mediaPreview.value.muted
    }
  }

  const fullscreenMediaPreviewVideo = async () => {
    const video = mediaPreviewVideoRef.value
    if (!video?.requestFullscreen) return
    try {
      await video.requestFullscreen()
    } catch {
      options.notify(
        '当前浏览器暂不支持视频全屏'
      )
    }
  }

  const syncMediaPreviewViewport = () => {
    mediaPreviewViewport.value = {
      width: window.innerWidth,
      height: window.innerHeight
    }
  }

  const chooseDownloadTarget = async (
    node: CanvasNode,
    filename: string
  ) => {
    const picker = (
      window as Window & {
        showSaveFilePicker?: (
          pickerOptions: Record<string, unknown>
        ) => Promise<any>
      }
    ).showSaveFilePicker
    if (typeof picker !== 'function') return null
    return await picker.call(
      window,
      downloadPickerOptions(node, filename)
    )
  }

  const readDownloadError = async (
    response: Response,
    fallback: string
  ) => {
    const data = await readApiResponse(response)
    return String(
      data.message || data.detail || fallback
    )
  }

  const fetchDownloadResponse = async (
    input: RequestInfo | URL,
    init: RequestInit,
    authenticated = false
  ) => {
    const controller = new AbortController()
    const timeout = window.setTimeout(
      () => controller.abort(),
      30_000
    )
    try {
      return await (authenticated ? authFetch : fetch)(
        input,
        {
          ...init,
          signal: controller.signal
        }
      )
    } catch (error) {
      if (controller.signal.aborted) {
        throw new Error(
          '下载接口响应超时，请稍后重试'
        )
      }
      throw error
    } finally {
      window.clearTimeout(timeout)
    }
  }

  const fetchMediaForDownload = async (
    url: string
  ) => {
    const isRemote = /^https?:\/\//i.test(url)
    const isManagedMedia = (
      url.startsWith('/api/upload/content/')
      || url.startsWith('/api/upload/image-content')
      || url.startsWith('/api/upload/media-content')
    )
    let proxyFailure = ''
    // Resolve the CDN URL through an authenticated same-origin JSON request,
    // then fetch its bytes without credentials. This avoids ever forwarding
    // session cookies to a media subdomain. If CDN CORS/authentication is not
    // ready, retry the object through the same-origin stream.
    if ((isRemote || isManagedMedia) && hasAuthSession()) {
      const ownedMediaUrl = (
        '/api/upload/media-content?url='
        + encodeURIComponent(url)
      )
      try {
        const resolveResponse = await fetchDownloadResponse(
          '/api/upload/download-url?url='
          + encodeURIComponent(url),
          {},
          true
        )
        const resolved = await readApiResponse(resolveResponse)
        if (!resolveResponse.ok) {
          throw new Error(
            resolved.message
            || `下载地址接口返回 HTTP ${resolveResponse.status}`
          )
        }
        const directUrl = String(resolved.data?.url || '').trim()
        if (directUrl) {
          const directResponse = await fetchDownloadResponse(
            directUrl,
            {
              mode: 'cors',
              credentials: 'omit'
            }
          )
          if (directResponse.ok) return directResponse
          throw new Error(
            `CDN 下载返回 HTTP ${directResponse.status}`
          )
        }
      } catch (error: any) {
        proxyFailure = (
          error?.message
          || '下载接口暂时不可用'
        )
      }
      try {
        const fallbackResponse = await fetchDownloadResponse(
          ownedMediaUrl,
          {},
          true
        )
        if (fallbackResponse.ok) return fallbackResponse
        proxyFailure = await readDownloadError(
          fallbackResponse,
          `下载接口返回 HTTP ${fallbackResponse.status}`
        )
      } catch (error: any) {
        proxyFailure = (
          error?.message
          || proxyFailure
          || '下载接口暂时不可用'
        )
      }
    }
    try {
      const response = await fetchDownloadResponse(
        url,
        {
          mode: isRemote
            ? 'cors'
            : 'same-origin',
          credentials: isRemote
            ? 'omit'
            : 'same-origin'
        }
      )
      if (!response.ok) {
        throw new Error(
          `文件服务器返回 HTTP ${response.status}`
        )
      }
      return response
    } catch {
      if (proxyFailure) {
        throw new Error(proxyFailure)
      }
      if (isRemote && !hasAuthSession()) {
        throw new Error(
          '请先登录后再下载该文件'
        )
      }
      throw new Error(
        '浏览器无法读取该文件，请检查网络后重试'
      )
    }
  }

  const updateDownloadProgress = (
    loaded: number,
    total: number
  ) => {
    mediaDownload.value.loaded = loaded
    mediaDownload.value.total = total
    mediaDownload.value.percent = total > 0
      ? Math.min(
          100,
          Math.round(loaded * 100 / total)
        )
      : 0
  }

  const streamDownload = async (
    response: Response,
    fileHandle: any,
    filename: string
  ) => {
    const total = Number(
      response.headers.get('content-length')
      || 0
    )
    const reader = response.body?.getReader()
    let loaded = 0
    let writable: any = null
    const chunks: BlobPart[] = []
    try {
      if (fileHandle) {
        try {
          writable = await fileHandle.createWritable()
        } catch {
          // Some browsers allow the picker but deny writing to its handle.
          // No bytes have been consumed: continue with the same response as
          // a normal browser download instead of exposing a DOMException.
          writable = null
        }
      }
      if (!reader) {
        const blob = await response.blob()
        updateDownloadProgress(
          blob.size,
          blob.size
        )
        if (writable) {
          await writable.write(blob)
        } else {
          chunks.push(blob)
        }
      } else {
        while (true) {
          const { done, value } = (
            await reader.read()
          )
          if (done) break
          if (!value) continue
          loaded += value.byteLength
          updateDownloadProgress(
            loaded,
            total
          )
          if (writable) {
            await writable.write(value)
          } else {
            chunks.push(value)
          }
        }
      }
      mediaDownload.value.phase = 'saving'
      if (writable) {
        await writable.close()
        writable = null
        return
      }
      const blob = new Blob(
        chunks,
        {
          type: (
            response.headers.get(
              'content-type'
            )
            || 'application/octet-stream'
          )
        }
      )
      const blobUrl = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = blobUrl
      link.download = filename
      link.rel = 'noopener'
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(
        () => URL.revokeObjectURL(blobUrl),
        60_000
      )
    } catch (error) {
      await reader
        ?.cancel()
        .catch(() => undefined)
      if (writable) {
        await writable
          .abort?.()
          .catch(() => undefined)
      }
      throw error
    } finally {
      reader?.releaseLock()
    }
  }

  const downloadMedia = async (
    node: CanvasNode
  ) => {
    const url = getNodeOutputUrl(node)
    if (!url) return
    if (mediaDownload.value.active) {
      return
    }
    const filename = mediaFileName(node, url)
    mediaDownload.value = {
      active: true,
      nodeId: node.id,
      filename,
      phase: 'choosing',
      loaded: 0,
      total: 0,
      percent: 0
    }
    try {
      let fileHandle: any = null
      try {
        fileHandle = await chooseDownloadTarget(
          node,
          filename
        )
      } catch (error: any) {
        if (error?.name === 'AbortError') return
      }
      mediaDownload.value.phase = 'downloading'
      const response = await fetchMediaForDownload(
        url
      )
      await streamDownload(
        response,
        fileHandle,
        filename
      )
    } catch (error: any) {
      options.notify(downloadFailureMessage(error))
    } finally {
      mediaDownload.value.active = false
    }
  }

  const downloadMediaCollection = async (
    node: CanvasNode,
    items: MediaDownloadItem[]
  ) => {
    const downloadable = items.filter(
      (item) => Boolean(String(item.url || '').trim())
    )
    if (!downloadable.length) return
    if (mediaDownload.value.active) {
      return
    }
    mediaDownload.value = {
      active: true,
      nodeId: node.id,
      filename: '',
      phase: 'downloading',
      loaded: 0,
      total: 0,
      percent: 0
    }
    try {
      for (const [index, item] of downloadable.entries()) {
        const downloadNode: CanvasNode = {
          ...(item.node || node),
          name: item.name || `${node.name}-${index + 1}`,
          outputUrl: item.url,
          data: {
            ...((item.node || node).data || {}),
            src: item.url
          }
        }
        const filename = mediaFileName(
          downloadNode,
          item.url
        )
        mediaDownload.value.filename = filename
        mediaDownload.value.phase = 'downloading'
        updateDownloadProgress(0, 0)
        const response = await fetchMediaForDownload(
          item.url
        )
        await streamDownload(
          response,
          null,
          filename
        )
      }
    } catch (error: any) {
      options.notify(downloadFailureMessage(error))
    } finally {
      mediaDownload.value.active = false
    }
  }

  const downloadMediaPreview = () => {
    const node = options.getNodes().find(
      (item) => (
        item.id === mediaPreview.value.nodeId
      )
    )
    if (node) void downloadMedia(node)
  }

  return {
    mediaDownload,
    mediaDownloadText,
    mediaPreview,
    mediaPreviewVideoRef,
    mediaPreviewVideoPlaying,
    mediaPreviewVideoCurrentTime,
    mediaPreviewVideoDuration,
    mediaPreviewInfoTitle,
    mediaPreviewPrimaryLabel,
    mediaPreviewDescription,
    mediaPreviewDialogStyle,
    openMediaPreview,
    closeMediaPreview,
    syncMediaPreviewMetadata,
    toggleMediaPreviewVideo,
    syncMediaPreviewVideoTime,
    seekMediaPreviewVideo,
    toggleMediaPreviewVideoMuted,
    fullscreenMediaPreviewVideo,
    syncMediaPreviewViewport,
    downloadMediaPreview,
    downloadMedia,
    downloadMediaCollection
  }
}
