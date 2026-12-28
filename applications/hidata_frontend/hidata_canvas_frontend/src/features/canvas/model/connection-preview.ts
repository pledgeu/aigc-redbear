type Point = { x: number; y: number }

/** The transient wire owns only its SVG path, not the Canvas render state. */
export function createConnectionPreview(options: {
  getPath: () => SVGPathElement | null
  getZoom: () => number
  requestFrame: (callback: FrameRequestCallback) => number
  cancelFrame: (id: number) => void
}) {
  let frame: number | null = null
  let pending: { start: Point; end: Point } | null = null

  const update = (start: Point, end: Point) => {
    pending = { start, end }
    if (frame !== null) return
    frame = options.requestFrame(() => {
      frame = null
      const points = pending
      pending = null
      const path = options.getPath()
      const rect = path?.ownerSVGElement?.getBoundingClientRect()
      if (!path || !rect || !points) return
      const zoom = options.getZoom()
      const sx = (points.start.x - rect.left) / zoom
      const sy = (points.start.y - rect.top) / zoom
      const ex = (points.end.x - rect.left) / zoom
      const ey = (points.end.y - rect.top) / zoom
      path.setAttribute('d', `M ${sx} ${sy} C ${sx + 70} ${sy}, ${ex - 70} ${ey}, ${ex} ${ey}`)
    })
  }

  const clear = () => {
    if (frame !== null) options.cancelFrame(frame)
    frame = null
    pending = null
    options.getPath()?.removeAttribute('d')
  }

  return { update, clear }
}
