import type {
  CanvasNode
} from '../../../entities/canvas/model/types'

export const MIN_IMAGE_NODE_SIZE = 120
export const MAX_IMAGE_NODE_SIZE = 2400

export type ImageResizeHandle =
  | 'nw'
  | 'n'
  | 'ne'
  | 'e'
  | 'se'
  | 's'
  | 'sw'
  | 'w'

export type ImageNodeLayout = {
  width: number
  height: number
  backgroundColor: string
}

export type ImageNodeRect = {
  x: number
  y: number
  width: number
  height: number
}

const clampSize = (value: number) => Math.max(
  MIN_IMAGE_NODE_SIZE,
  Math.min(MAX_IMAGE_NODE_SIZE, value)
)

export const getStoredImageNodeSize = (
  node: CanvasNode
) => {
  if (node.type !== 'image') return null
  const width = Number(node.data?.imageLayout?.width || 0)
  const height = Number(node.data?.imageLayout?.height || 0)
  if (
    !Number.isFinite(width)
    || !Number.isFinite(height)
    || width <= 0
    || height <= 0
  ) return null
  return {
    width: clampSize(width),
    height: clampSize(height)
  }
}

export const getImageNodeBackgroundColor = (
  node: CanvasNode
) => {
  const value = String(
    node.data?.imageLayout?.backgroundColor || 'transparent'
  ).trim().toLowerCase()
  if (value === 'transparent') return value
  return /^#[0-9a-f]{6}$/.test(value)
    ? value
    : 'transparent'
}

export const imageNodeLayout = (
  node: CanvasNode,
  fallbackSize: { width: number; height: number }
): ImageNodeLayout => ({
  width: getStoredImageNodeSize(node)?.width
    || clampSize(fallbackSize.width),
  height: getStoredImageNodeSize(node)?.height
    || clampSize(fallbackSize.height),
  backgroundColor: getImageNodeBackgroundColor(node)
})

/**
 * Photoshop-style frame resize. Corner handles preserve the current ratio by
 * default; holding Shift lets the user resize freely. Edge handles always
 * change one axis so a background strip can be added around the source image.
 */
export const resizeImageNodeRect = (
  origin: ImageNodeRect,
  handle: ImageResizeHandle,
  deltaX: number,
  deltaY: number,
  preserveAspectRatio: boolean
): ImageNodeRect => {
  const movesLeft = handle.includes('w')
  const movesRight = handle.includes('e')
  const movesTop = handle.includes('n')
  const movesBottom = handle.includes('s')
  const isCorner = (movesLeft || movesRight) && (movesTop || movesBottom)

  if (isCorner && preserveAspectRatio) {
    const directionX = movesRight ? 1 : -1
    const directionY = movesBottom ? 1 : -1
    const denominator = origin.width ** 2 + origin.height ** 2
    const scaleDelta = denominator > 0
      ? (
          directionX * deltaX * origin.width
          + directionY * deltaY * origin.height
        ) / denominator
      : 0
    const minimumScale = Math.max(
      MIN_IMAGE_NODE_SIZE / origin.width,
      MIN_IMAGE_NODE_SIZE / origin.height
    )
    const maximumScale = Math.min(
      MAX_IMAGE_NODE_SIZE / origin.width,
      MAX_IMAGE_NODE_SIZE / origin.height
    )
    const scale = Math.max(
      minimumScale,
      Math.min(maximumScale, 1 + scaleDelta)
    )
    const width = origin.width * scale
    const height = origin.height * scale
    return {
      x: movesLeft
        ? origin.x + origin.width - width
        : origin.x,
      y: movesTop
        ? origin.y + origin.height - height
        : origin.y,
      width,
      height
    }
  }

  const desiredLeft = movesLeft
    ? origin.x + deltaX
    : origin.x
  const desiredRight = movesRight
    ? origin.x + origin.width + deltaX
    : origin.x + origin.width
  const desiredTop = movesTop
    ? origin.y + deltaY
    : origin.y
  const desiredBottom = movesBottom
    ? origin.y + origin.height + deltaY
    : origin.y + origin.height
  const width = clampSize(desiredRight - desiredLeft)
  const height = clampSize(desiredBottom - desiredTop)

  return {
    x: movesLeft
      ? origin.x + origin.width - width
      : origin.x,
    y: movesTop
      ? origin.y + origin.height - height
      : origin.y,
    width,
    height
  }
}
