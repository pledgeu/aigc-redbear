import type {
  CanvasNode,
  CanvasNodeType
} from '../../../entities/canvas/model/types'
import {
  getNodeOutputUrl
} from './media-presentation.ts'
import {
  getStoredImageNodeSize
} from './image-node-layout.ts'

export const MIN_CANVAS_ZOOM = 1 / 64
export const MAX_CANVAS_ZOOM = 32
export const DEFAULT_CANVAS_ZOOM = .68
export const MAX_AUTO_FIT_ZOOM = .82

export const clampCanvasZoom = (
  value: number
) => Math.max(
  MIN_CANVAS_ZOOM,
  Math.min(
    MAX_CANVAS_ZOOM,
    Number.isFinite(value) ? value : 1
  )
)

export const getCanvasAutoFitZoom = (
  viewportWidth: number,
  viewportHeight: number,
  contentWidth: number,
  contentHeight: number,
  padding = 180
) => {
  const availableWidth = Math.max(1, viewportWidth - padding)
  const availableHeight = Math.max(1, viewportHeight - padding)
  const width = Math.max(1, contentWidth)
  const height = Math.max(1, contentHeight)
  return Math.max(
    MIN_CANVAS_ZOOM,
    Math.min(
      MAX_AUTO_FIT_ZOOM,
      availableWidth / width,
      availableHeight / height
    )
  )
}

export type CanvasContentBounds = { minX: number; minY: number; maxX: number; maxY: number }

/** Fit the complete editing area, including the composer, between the fixed controls. */
export const getCanvasFocusViewport = (
  viewportWidth: number,
  viewportHeight: number,
  bounds: CanvasContentBounds
) => {
  const narrow = viewportWidth <= 640
  const left = narrow ? 64 : 96
  const right = narrow ? 20 : 48
  const top = narrow ? 128 : 104
  const bottom = narrow ? 82 : 100
  const availableWidth = Math.max(1, viewportWidth - left - right)
  const availableHeight = Math.max(1, viewportHeight - top - bottom)
  const width = Math.max(1, bounds.maxX - bounds.minX)
  const height = Math.max(1, bounds.maxY - bounds.minY)
  const zoom = clampCanvasZoom(Math.min(
    DEFAULT_CANVAS_ZOOM,
    availableWidth / width,
    availableHeight / height,
    // A single editor should not occupy the entire width of a desktop canvas.
    (narrow ? availableWidth : Math.min(900, viewportWidth * .64)) / width
  ))
  return {
    zoom,
    panX: left + availableWidth / 2 - (bounds.minX + width / 2) * zoom,
    panY: top + availableHeight / 2 - (bounds.minY + height / 2) * zoom
  }
}

export const normalizeWheelDelta = (
  value: number,
  mode: number,
  viewportSize: number
) => {
  if (mode === 1) return value * 16
  if (mode === 2) return value * viewportSize
  return value
}

export const parseCanvasAspectRatio = (
  value: unknown
) => {
  const match = String(value || '')
    .trim()
    .match(/^(\d+(?:\.\d+)?)\s*[:/]\s*(\d+(?:\.\d+)?)$/)
  if (!match) return 0
  const width = Number(match[1])
  const height = Number(match[2])
  return width > 0 && height > 0
    ? width / height
    : 0
}

export const fitMediaNodeSize = (
  aspectRatio: number
) => {
  if (
    !Number.isFinite(aspectRatio)
    || aspectRatio <= 0
  ) return null
  if (aspectRatio >= 1) {
    const height = Math.min(390, 690 / aspectRatio)
    return {
      width: height * aspectRatio,
      height
    }
  }
  return {
    width: 390 * aspectRatio,
    height: 390
  }
}

export const getMediaNodeSize = (
  node: CanvasNode
) => {
  const storedImageSize = getStoredImageNodeSize(node)
  if (storedImageSize) return storedImageSize
  const configuredSize = fitMediaNodeSize(
    parseCanvasAspectRatio(node.config?.ratio)
  )
  const hasMedia = Boolean(getNodeOutputUrl(node))
  const measuredAspectRatio = Number(
    node.data?.mediaAspectRatio || 0
  )
  // Once a node has real media, its intrinsic ratio is the source of truth.
  // The configured ratio only describes the next generation request and can
  // differ from imported media or from a provider's actual output.
  if (
    hasMedia
    && Number.isFinite(measuredAspectRatio)
    && measuredAspectRatio > 0
  ) {
    const measuredSize = fitMediaNodeSize(
      measuredAspectRatio
    )
    if (measuredSize) return measuredSize
  }
  const mediaWidth = Number(node.data?.mediaWidth || 0)
  const mediaHeight = Number(node.data?.mediaHeight || 0)
  if (hasMedia && mediaWidth > 0 && mediaHeight > 0) {
    const measuredSize = fitMediaNodeSize(
      mediaWidth / mediaHeight
    )
    if (measuredSize) return measuredSize
  }
  if (
    node.data?.ratioOverride === node.config?.ratio
    && configuredSize
  ) return configuredSize
  if (mediaWidth > 0 && mediaHeight > 0) {
    const measuredSize = fitMediaNodeSize(
      mediaWidth / mediaHeight
    )
    if (measuredSize) return measuredSize
  }
  if (configuredSize) return configuredSize
  return node.type === 'video'
    ? { width: 690, height: 390 }
    : { width: 390, height: 390 }
}

export const getCanvasNodeSize = (
  node: CanvasNode
) => {
  if (node.data?.characterSheet) return { width: 560, height: node.data.characterSheet.voiceUrl ? 720 : 634 }
  if (node.config?.output_mode === 'element_replacement') return { width: 480, height: 850 }
  if (
    node.type === 'image'
    || node.type === 'video'
  ) return getMediaNodeSize(node)
  if (node.type === 'text' && node.config?.output_mode === 'story_production') return { width: 390, height: 480 }
  if (node.type === 'scene3d' || (node.type === 'text' && node.config?.output_mode === 'scene3d')) return { width: 800, height: 540 }
  if (node.type === 'music') {
    return getNodeOutputUrl(node)
      ? { width: 630, height: 285 }
      : { width: 690, height: 310 }
  }
  return { width: 390, height: 390 }
}

export const getPromptCardSize = (
  type: CanvasNodeType
) => {
  if (type === 'image') {
    return { width: 1360, height: 340 }
  }
  if (type === 'video') {
    return { width: 1280, height: 320 }
  }
  if (type === 'music') {
    return { width: 980, height: 370 }
  }
  return { width: 1260, height: 330 }
}

/**
 * Ids of nodes hit by a rubber-band selection drawn in stage coordinates.
 * Uses board geometry so selection also works with virtualized/offscreen
 * nodes; hitting any grouped node selects its whole group.
 */
export const getCanvasSelectionBoxNodeIds = (
  nodes: CanvasNode[],
  box: { startX: number; startY: number; currentX: number; currentY: number },
  stage: { left: number; top: number },
  viewport: { panX: number; panY: number; zoom: number }
) => {
  const left = stage.left + Math.min(box.startX, box.currentX)
  const right = stage.left + Math.max(box.startX, box.currentX)
  const top = stage.top + Math.min(box.startY, box.currentY)
  const bottom = stage.top + Math.max(box.startY, box.currentY)
  const boxNodes = nodes.filter((node) => {
    if (node.data?.hiddenFromCanvas) return false
    const size = getCanvasNodeSize(node)
    const x = stage.left + viewport.panX + node.x * viewport.zoom
    const y = stage.top + viewport.panY + node.y * viewport.zoom
    return x + size.width * viewport.zoom >= left && x <= right
      && y + size.height * viewport.zoom >= top && y <= bottom
  })
  const groupIds = new Set(boxNodes.map((node) => node.data?.groupId).filter(Boolean))
  if (!groupIds.size) return boxNodes.map(node => node.id)
  const hits = new Set(boxNodes)
  return nodes.filter((node) => !node.data?.hiddenFromCanvas && (
    hits.has(node) || (node.data?.groupId && groupIds.has(node.data.groupId))
  )).map((node) => node.id)
}

/**
 * Board-space movement for a pointer drag. With a snap anchor (the dragged
 * node's origin) the anchor lands on the 36px grid and every moving node
 * shifts by the same delta.
 */
export const getCanvasDragDelta = (
  clientDeltaX: number,
  clientDeltaY: number,
  zoom: number,
  snapAnchor?: { x: number; y: number }
) => {
  let deltaX = clientDeltaX / zoom
  let deltaY = clientDeltaY / zoom
  if (snapAnchor) {
    const snapSize = 36
    deltaX = Math.round((snapAnchor.x + deltaX) / snapSize) * snapSize - snapAnchor.x
    deltaY = Math.round((snapAnchor.y + deltaY) / snapSize) * snapSize - snapAnchor.y
  }
  return { deltaX, deltaY }
}
