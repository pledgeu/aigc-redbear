import type {
  CanvasNode
} from '../../../entities/canvas/model/types'

export const getNodeOutputUrl = (node: CanvasNode) => (
  node.outputUrl
  || node.outputs?.image_url
  || node.outputs?.video_url
  || node.outputs?.audio_url
  || node.outputs?.cdn
  || node.data?.src
  || ''
)

export const hasUploadedMedia = (node: CanvasNode) => {
  const src = String(node.data?.src || node.outputUrl || '')
  const hasLocalFile = Boolean(node.data?.fileName || node.data?.mime)
  return (
    hasLocalFile
    && !node.data?.generatedFrom
    && !node.data?.generatedInPlace
    && !src.startsWith('/uploads/')
    && !src.includes('/uploads/')
  )
}

/**
 * Use a small, authenticated representation for media that is only painted
 * inside a Canvas card.  The original URL remains on the node and continues
 * to be used by generation, editing, download and the full-screen preview.
 */
export const canvasMediaThumbnailUrl = (value: string) => {
  const url = String(value || '').trim()
  if (!url || url.startsWith('blob:') || url.startsWith('data:')) {
    return url
  }
  try {
    const parsed = new URL(url, window.location.href)
    if (
      parsed.origin === window.location.origin
      && parsed.pathname.startsWith('/api/upload/content/')
    ) {
      parsed.searchParams.set('thumbnail', 'true')
      parsed.searchParams.set('variant', 'canvas')
      return `${parsed.pathname}${parsed.search}${parsed.hash}`
    }
  } catch {
    return url
  }
  if (/^https?:\/\//i.test(url)) {
    return `/api/upload/thumbnail?variant=canvas&url=${encodeURIComponent(url)}`
  }
  return url
}

/**
 * Return the authenticated, same-origin byte endpoint used by Canvas image
 * tools.  `/api/upload/content/{id}` may redirect to private OSS in
 * production; that is suitable for an `<img>` but a browser `fetch()` cannot
 * read the redirected response unless OSS enables CORS.  The image-content
 * endpoint verifies ownership and streams the bytes without that redirect.
 */
export const canvasImageContentUrl = (value: string) => {
  const url = String(value || '').trim()
  if (
    !url
    || /^(?:blob|data):/i.test(url)
    || url.startsWith('/api/upload/image-content')
  ) {
    return url
  }
  return (
    '/api/upload/image-content?url='
    + encodeURIComponent(url)
  )
}

export const getNodeCanvasThumbnailUrl = (node: CanvasNode) => (
  node.type === 'image' && mediaFileExtension(node, getNodeOutputUrl(node)) === 'gif'
    ? getNodeOutputUrl(node)
    : canvasMediaThumbnailUrl(getNodeOutputUrl(node))
)

export const mediaFileExtension = (
  node: CanvasNode,
  url: string
) => {
  const pathname = (() => {
    try {
      return new URL(
        url,
        typeof window === 'undefined'
          ? 'http://localhost'
          : window.location.href
      ).pathname
    } catch {
      return ''
    }
  })()
  const match = pathname.match(/\.([a-z0-9]{2,5})$/i)
  const extension = String(match?.[1] || '').toLowerCase()
  const allowed = node.type === 'video'
    ? ['mp4', 'webm', 'mov', 'mpeg', 'avi']
    : node.type === 'music'
      ? ['mp3', 'wav', 'm4a', 'aac', 'ogg', 'webm']
      : ['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp']
  if (allowed.includes(extension)) return extension
  if (node.type === 'image') {
    // Opaque media URLs have no suffix; a bundle's PNG shares provider
    // metadata with its GIF. Prefer the individual file's format.
    const ownFormat = node.outputs?.metadata?.output_format
    if (ownFormat === 'gif' || ownFormat === 'png') return ownFormat
    const filename = String(node.outputs?.file_name || node.data?.fileName || '')
    const format = node.outputs?.metadata?.provider_metadata?.output_format
    if (format === 'gif' || node.outputs?.mime_type === 'image/gif'
      || /\.gif$/i.test(filename) || /^data:image\/gif[;,]/i.test(url)) return 'gif'
  }
  if (node.type === 'video') return 'mp4'
  if (node.type === 'music') return 'mp3'
  return 'png'
}

export const mediaFileName = (
  node: CanvasNode,
  url = getNodeOutputUrl(node)
) => {
  const extension = mediaFileExtension(node, url)
  const baseName = String(node.name || node.type || 'media')
    .replace(/\.[a-z0-9]{2,5}$/i, '')
  const cleanName = baseName
    .replace(/[^\w\u4e00-\u9fff-]+/g, '-')
    .replace(/^-+|-+$/g, '')
  return (
    `${cleanName || node.type}-${Date.now()}.${extension}`
  )
}

const greatestCommonDivisor = (
  a: number,
  b: number
): number => (
  b
    ? greatestCommonDivisor(b, a % b)
    : a
)

export const previewRatio = (
  width: number,
  height: number,
  fallback = ''
) => {
  if (!(width > 0 && height > 0)) return fallback || '—'
  const value = width / height
  const commonRatios = [
    ['21:9', 21 / 9],
    ['2:1', 2],
    ['16:9', 16 / 9],
    ['4:3', 4 / 3],
    ['1:1', 1],
    ['3:4', 3 / 4],
    ['9:16', 9 / 16]
  ] as const
  const closest = commonRatios.reduce(
    (best, item) => (
      Math.abs(item[1] - value)
        < Math.abs(best[1] - value)
        ? item
        : best
    )
  )
  if (
    Math.abs(closest[1] - value) / closest[1]
    < 0.025
  ) {
    return closest[0]
  }
  const divisor = greatestCommonDivisor(
    Math.round(width),
    Math.round(height)
  ) || 1
  return (
    `${Math.round(width) / divisor}:`
    + `${Math.round(height) / divisor}`
  )
}

export const formatMediaFileSize = (size: number) => {
  if (!(size > 0)) return '—'
  if (size >= 1024 * 1024) {
    return `${(size / 1024 / 1024).toFixed(1)} MB`
  }
  if (size >= 1024) {
    return `${(size / 1024).toFixed(1)} KB`
  }
  return `${size} B`
}

export const formatMediaPreviewDate = (value: string) => {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const parts = new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit'
  }).formatToParts(date)
  const valueOf = (type: Intl.DateTimeFormatPartTypes) => (
    parts.find((part) => part.type === type)?.value || ''
  )
  return `${valueOf('year')}/${valueOf('month')}/${valueOf('day')}`
}

export const formatMediaPreviewTime = (
  seconds: number
) => {
  if (!Number.isFinite(seconds) || seconds < 0) {
    return '0:00'
  }
  const minutes = Math.floor(seconds / 60)
  const remainder = Math.floor(seconds % 60)
  return `${minutes}:${String(remainder).padStart(2, '0')}`
}

export const downloadPickerOptions = (
  node: CanvasNode,
  filename: string
) => {
  const extension = (
    `.${filename.split('.').pop() || mediaFileExtension(node, '')}`
  )
  const mimeByExtension: Record<string, string> = {
    '.png': 'image/png',
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.webp': 'image/webp',
    '.gif': 'image/gif',
    '.bmp': 'image/bmp',
    '.mp4': 'video/mp4',
    '.webm': node.type === 'music'
      ? 'audio/webm'
      : 'video/webm',
    '.mov': 'video/quicktime',
    '.mpeg': 'video/mpeg',
    '.avi': 'video/x-msvideo',
    '.mp3': 'audio/mpeg',
    '.wav': 'audio/wav',
    '.m4a': 'audio/mp4',
    '.aac': 'audio/aac',
    '.ogg': 'audio/ogg'
  }
  const mime = mimeByExtension[extension.toLowerCase()]
    || (
      node.type === 'video'
        ? 'video/mp4'
        : node.type === 'music'
          ? 'audio/mpeg'
          : 'image/png'
    )
  const description = node.type === 'video'
    ? '视频文件'
    : node.type === 'music'
      ? '音频文件'
      : '图片文件'
  return {
    suggestedName: filename,
    types: [
      {
        description,
        accept: {
          [mime]: [extension]
        }
      }
    ]
  }
}

export const isVideoMergeResult = (
  node: CanvasNode | undefined | null
) => Boolean(
  node?.type === 'video'
  && (
    node.data?.mergeSkill
    || node.data?.nodeRole === 'composite_result'
    || node.data?.operation === 'video_merge'
    || node.inputs?.operation === 'video_merge'
  )
)
