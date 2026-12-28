/** Version snapshots and selection preserve the authored node and its durable task. */
import type { CanvasNode } from '../../../entities/canvas/model/types.ts'
import { canvasMediaThumbnailUrl, getNodeOutputUrl, isVideoMergeResult } from './media-presentation.ts'

export type MediaGenerationVersion = {
  id: string
  url: string
  prompt: string
  taskId: string
  createdAt: number
  outputs: Record<string, any>
  config: Record<string, any>
  data: Record<string, any>
}
export type ImageGenerationVersion = MediaGenerationVersion
export const isCanvasGeneratedMediaNode = (node: CanvasNode) => (
  (node.type === 'image' || node.type === 'video')
  && !isVideoMergeResult(node)
  && Boolean(
    node.taskId
    || node.data?.generatedFrom
    || node.data?.generatedInPlace
    || (
      node.type === 'image'
      && node.data?.imageFeatureSourceId
    )
  )
)
export const isCanvasGeneratedImageNode = (node: CanvasNode) => (
  node.type === 'image' && isCanvasGeneratedMediaNode(node)
)
export const getMediaGenerationVersionKeys = (node: CanvasNode) => (
  node.type === 'video'
    ? {
        versions: 'videoGenerationVersions',
        active: 'activeVideoGenerationVersionId',
        locked: 'videoVersionSelectionLocked',
        selectedAt: 'videoVersionSelectedAt'
      }
    : {
        versions: 'imageGenerationVersions',
        active: 'activeImageGenerationVersionId',
        locked: 'imageVersionSelectionLocked',
        selectedAt: 'imageVersionSelectedAt'
      }
)
export const mediaGenerationVersionDataKeys = [
  'previewUrl',
  'poster',
  'mediaWidth',
  'mediaHeight',
  'mediaAspectRatio',
  'mediaDuration',
  'fileName',
  'fileSize',
  'createdAt'
]
export const getMediaGenerationVersionData = (node: CanvasNode) => {
  const source = node.data || {}
  return mediaGenerationVersionDataKeys.reduce<Record<string, any>>((result, key) => {
    if (source[key] !== undefined) result[key] = source[key]
    return result
  }, {})
}
export const getMediaGenerationVersions = (
  node: CanvasNode
): MediaGenerationVersion[] => {
  if (
    node.type !== 'image'
    && node.type !== 'video'
  ) return []
  const keys = getMediaGenerationVersionKeys(node)
  const rawVersions = node.data?.[keys.versions]
  const versions = Array.isArray(rawVersions)
    ? rawVersions
      .map((item: any, index: number) => {
        const url = String(item?.url || '').trim()
        if (!url) return null
        return {
          id: String(
            item?.id
            || item?.taskId
            || `${node.type}-version-${index}-${url}`
          ),
          url,
          prompt: String(item?.prompt || ''),
          taskId: String(item?.taskId || ''),
          createdAt: Number(item?.createdAt || 0),
          outputs: item?.outputs && typeof item.outputs === 'object'
            ? { ...item.outputs }
            : {},
          config: item?.config && typeof item.config === 'object'
            ? { ...item.config }
            : {},
          data: item?.data && typeof item.data === 'object'
            ? { ...item.data }
            : {}
        } satisfies MediaGenerationVersion
      })
      .filter(Boolean) as MediaGenerationVersion[]
    : []
  const currentUrl = String(getNodeOutputUrl(node) || '').trim()
  if (
    currentUrl
    && isCanvasGeneratedMediaNode(node)
    && !versions.some((item) => item.url === currentUrl)
  ) {
    versions.push({
      id: String(
        node.data?.[keys.active]
        || node.taskId
        || `${node.type}-version-current-${currentUrl}`
      ),
      url: currentUrl,
      prompt: String(node.inputs?.prompt || ''),
      taskId: String(node.taskId || ''),
      createdAt: Number(
        node.data?.generatedAt
        || node.data?.createdAt
        || 0
      ),
      outputs: { ...(node.outputs || {}) },
      config: { ...(node.config || {}) },
      data: getMediaGenerationVersionData(node)
    })
  }
  return versions
}
export const getImageGenerationVersions = (
  node: CanvasNode
): ImageGenerationVersion[] => (
  node.type === 'image'
    ? getMediaGenerationVersions(node)
    : []
)
export const getVideoGenerationVersions = (
  node: CanvasNode
): MediaGenerationVersion[] => (
  node.type === 'video'
    ? getMediaGenerationVersions(node)
    : []
)
export const getImageVersionThumbnailUrl = (
  url: string
) => canvasMediaThumbnailUrl(url)
export const getVideoVersionPoster = (
  version: MediaGenerationVersion
) => String(
  version.data.previewUrl
  || version.data.poster
  || version.outputs.thumbnail_url
  || version.outputs.thumbnailUrl
  || version.outputs.cover_url
  || version.outputs.coverUrl
  || version.outputs.poster
  || ''
)
export const isActiveMediaGenerationVersion = (
  node: CanvasNode,
  version: MediaGenerationVersion
) => {
  const keys = getMediaGenerationVersionKeys(node)
  const activeId = String(
    node.data?.[keys.active] || ''
  )
  return activeId
    ? activeId === version.id
    : getNodeOutputUrl(node) === version.url
}
export const isActiveImageGenerationVersion = isActiveMediaGenerationVersion
export const applyMediaGenerationVersion = (node: CanvasNode, versionId: string) => {
  if (node.status === 'running' || node.status === 'uploading') return
  const mediaGenerationVersions = getMediaGenerationVersions(node)
  const version = mediaGenerationVersions.find(
    (item) => item.id === versionId
  )
  if (!version) return
  const keys = getMediaGenerationVersionKeys(node)
  const mediaOutputKey = node.type === 'video'
    ? 'video_url'
    : 'image_url'
  node.outputUrl = version.url
  node.outputs = {
    ...version.outputs,
    [mediaOutputKey]: version.outputs[mediaOutputKey] || version.url
  }
  node.taskId = version.taskId || undefined
  node.status = 'succeeded'
  node.error = undefined
  node.config = {
    ...(node.config || {}),
    ...version.config
  }
  node.inputs = {
    ...(node.inputs || {}),
    prompt: version.prompt
  }
  const currentData = node.data || {}
  const baseData = node.type === 'video'
    ? Object.fromEntries(
        Object.entries(currentData).filter(
          ([key]) => !mediaGenerationVersionDataKeys.includes(key)
        )
      )
    : currentData
  node.data = {
    ...baseData,
    ...version.data,
    promptDraft: version.prompt,
    src: version.url,
    [keys.versions]: mediaGenerationVersions,
    [keys.active]: version.id,
    // A workflow save that started before this click may still return the
    // previously active result. Keep the user's explicit choice authoritative
    // until a new generation actually starts/completes on this node.
    [keys.locked]: true,
    [keys.selectedAt]: Date.now()
  }
  return version
}

/** The preview describes the displayed image, independently of the next draft. */
export const getMediaGenerationPrompt = (node: CanvasNode) => {
  if (node.type !== 'image' && node.type !== 'video') return ''
  const currentUrl = getNodeOutputUrl(node)
  const keys = getMediaGenerationVersionKeys(node)
  const versions = getMediaGenerationVersions(node)
  const active = versions.find((version) => version.id === node.data?.[keys.active] && version.url === currentUrl)
    || versions.find((version) => version.url === currentUrl)
  return active?.prompt ?? String(node.data?.generationPrompt || '')
}
