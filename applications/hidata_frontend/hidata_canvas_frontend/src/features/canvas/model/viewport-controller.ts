/** Coordinate transforms and navigation, independent of generation and persistence. */
import type { Ref } from 'vue'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import { clampCanvasZoom, DEFAULT_CANVAS_ZOOM, getCanvasAutoFitZoom, getCanvasFocusViewport,
  normalizeWheelDelta, getCanvasNodeSize as getNodeSize } from './canvas-geometry'

type ViewportOptions = {
  nodes: Ref<CanvasNode[]>
  zoom: Ref<number>
  panX: Ref<number>
  panY: Ref<number>
  canvasViewportSize: Ref<{ width: number; height: number }>
  minimapModel: Readonly<Ref<{ minX: number; minY: number; width: number; height: number }>>
  isInsidePromptInput: (target: EventTarget | null) => boolean
  closeContextMenu: () => void
}

export const createCanvasViewportController = ({
  nodes, zoom, panX, panY, canvasViewportSize, minimapModel, isInsidePromptInput, closeContextMenu
}: ViewportOptions) => {
  const syncCanvasViewport = () => {
    const stage = document.querySelector('.canvas-stage')?.getBoundingClientRect()
    if (!stage) return
    const previous = canvasViewportSize.value
    canvasViewportSize.value = { width: Math.max(1, stage.width), height: Math.max(1, stage.height) }
    if (previous.width > 1 && (previous.width !== stage.width || previous.height !== stage.height)) {
      const selected = document.querySelector<HTMLElement>('.tap-node.is-selected')
      if (selected?.dataset.nodeId && selected.querySelector('.tap-prompt-card')) centerCanvasOnNode(selected.dataset.nodeId)
    }
  }

  const recenterCanvasFromMinimap = (event: MouseEvent) => {
    const rect = (event.currentTarget as HTMLElement).getBoundingClientRect()
    if (!rect.width || !rect.height) return
    const bounds = minimapModel.value
    const worldX = bounds.minX + ((event.clientX - rect.left) / rect.width) * bounds.width
    const worldY = bounds.minY + ((event.clientY - rect.top) / rect.height) * bounds.height
    panX.value = canvasViewportSize.value.width / 2 - worldX * zoom.value
    panY.value = canvasViewportSize.value.height / 2 - worldY * zoom.value
  }

  const applyCanvasZoom = (requestedZoom: number, anchorX?: number, anchorY?: number) => {
    const canvasRect = document.querySelector('.canvas-stage')?.getBoundingClientRect()
    if (!canvasRect) {
      zoom.value = clampCanvasZoom(requestedZoom)
      return
    }
    const oldZoom = clampCanvasZoom(zoom.value)
    const nextZoom = clampCanvasZoom(requestedZoom)
    const pointerX = anchorX ?? canvasRect.width / 2
    const pointerY = anchorY ?? canvasRect.height / 2
    const worldX = (pointerX - panX.value) / oldZoom
    const worldY = (pointerY - panY.value) / oldZoom
    zoom.value = nextZoom
    panX.value = pointerX - worldX * nextZoom
    panY.value = pointerY - worldY * nextZoom
  }

  const handleCanvasWheel = (event: WheelEvent) => {
    const wantsZoom = event.ctrlKey || event.metaKey
    const target = event.target as HTMLElement | null
    // The page listens in capture phase, before the menu can stop bubbling.
    // Let the menu scroll natively without dismissing it or panning the board.
    if (target?.closest('.tap-node-menu, .canvas-shortcuts-panel, .character-studio-backdrop, .element-replacement')) {
      if (wantsZoom) event.preventDefault()
      return
    }
    if (target?.closest('.canvas-scene3d__viewport, .tap-image-feature-panel, .tap-image-grid-panel, .tap-image-version-picker-side')) return
    // Normal scrolling remains available inside editors and fixed controls.
    // Ctrl/Command + wheel is always captured at the page boundary so the
    // browser cannot zoom the whole application shell.
    if (!wantsZoom && (
      isInsidePromptInput(event.target) ||
      target?.closest('.canvas-topbar, .canvas-bottom-tools, .canvas-asset-library-modal, .canvas-portrait-library-modal, .canvas-asset-manager, .canvas-image-editor-backdrop')
    )) return
    if (target?.closest('.canvas-image-editor-backdrop')) return
    event.preventDefault()
    closeContextMenu()
    const canvasRect = document.querySelector('.canvas-stage')?.getBoundingClientRect()
    if (!canvasRect) return
    const deltaX = normalizeWheelDelta(event.deltaX, event.deltaMode, canvasRect.width)
    const deltaY = normalizeWheelDelta(event.deltaY, event.deltaMode, canvasRect.height)
    if (wantsZoom) {
      const pointerX = event.clientX - canvasRect.left
      const pointerY = event.clientY - canvasRect.top
      // Cap a single event so mouse wheels cannot cause a huge zoom jump,
      // while retaining the fine-grained feel of a trackpad pinch gesture.
      const zoomExponent = Math.max(-0.32, Math.min(0.32, -deltaY * 0.002))
      const zoomFactor = Math.exp(zoomExponent)
      applyCanvasZoom(zoom.value * zoomFactor, pointerX, pointerY)
      return
    }
    panX.value -= event.shiftKey && Math.abs(deltaX) < Math.abs(deltaY) ? deltaY : deltaX
    panY.value -= event.shiftKey ? 0 : deltaY
  }

  const setZoom = (event: Event) => {
    applyCanvasZoom(2 ** Number((event.target as HTMLInputElement).value))
  }

  const zoomBy = (factor: number) => {
    applyCanvasZoom(zoom.value * factor)
  }

  const resetZoom = () => {
    applyCanvasZoom(1)
  }

  const fitCanvas = () => {
    centerCanvasOnNodes()
  }

  const mountedCards = () => {
    const cards = new Map<string, HTMLElement>()
    document.querySelectorAll<HTMLElement>('.tap-node').forEach(element => {
      const id = element.dataset.nodeId
      if (id !== undefined && !cards.has(id)) cards.set(id, element)
    })
    return cards
  }

  const getEditingBounds = (node: CanvasNode, stage: DOMRect, element?: HTMLElement) => {
    const size = getNodeSize(node)
    const bounds = { minX: node.x, minY: node.y - 42, maxX: node.x + size.width, maxY: node.y + size.height }
    // Absolute-positioned composers do not contribute to the node's own box.
    // Measure the rendered UI so video/audio/expanded editors use their actual size.
    element?.querySelectorAll<HTMLElement>(':scope > .tap-prompt-card, :scope > .tap-node-source-actions, :scope > .tap-node-label, :scope > .tap-node-image-tools')
      .forEach(item => {
        const rect = item.getBoundingClientRect()
        if (!rect.width || !rect.height) return
        bounds.minX = Math.min(bounds.minX, (rect.left - stage.left - panX.value) / zoom.value)
        bounds.minY = Math.min(bounds.minY, (rect.top - stage.top - panY.value) / zoom.value)
        bounds.maxX = Math.max(bounds.maxX, (rect.right - stage.left - panX.value) / zoom.value)
        bounds.maxY = Math.max(bounds.maxY, (rect.bottom - stage.top - panY.value) / zoom.value)
      })
    return bounds
  }

  const centerCanvasOnNodes = (): void => {
    const visibleNodes = nodes.value.filter(node => !node.data?.hiddenFromCanvas)
    if (!visibleNodes.length) {
      zoom.value = DEFAULT_CANVAS_ZOOM
      panX.value = 0
      panY.value = 0
      return
    }
    const stage = document.querySelector('.canvas-stage')?.getBoundingClientRect()
    if (!stage) return
    if (visibleNodes.length === 1) return centerCanvasOnNode(visibleNodes[0]!.id)
    const cards = mountedCards()
    const bounds = visibleNodes.reduce((acc, node) => {
      const editing = getEditingBounds(node, stage, cards.get(node.id))
      return {
        minX: Math.min(acc.minX, editing.minX),
        minY: Math.min(acc.minY, editing.minY),
        maxX: Math.max(acc.maxX, editing.maxX),
        maxY: Math.max(acc.maxY, editing.maxY)
      }
    }, { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity })
    const width = Math.max(1, bounds.maxX - bounds.minX)
    const height = Math.max(1, bounds.maxY - bounds.minY)
    const viewportWidth = Math.max(1, stage.width)
    const viewportHeight = Math.max(1, stage.height)
    const nextZoom = getCanvasAutoFitZoom(viewportWidth, viewportHeight, width, height)
    zoom.value = Number.isFinite(nextZoom) ? nextZoom : DEFAULT_CANVAS_ZOOM
    panX.value = viewportWidth / 2 - (bounds.minX + width / 2) * zoom.value
    panY.value = viewportHeight / 2 - (bounds.minY + height / 2) * zoom.value + 24
  }

  const centerCanvasOnNode = (nodeId: string): void => {
    const node = nodes.value.find((item) => item.id === nodeId)
    const stage = document.querySelector('.canvas-stage')?.getBoundingClientRect()
    if (!node || !stage) return centerCanvasOnNodes()
    const viewport = getCanvasFocusViewport(stage.width, stage.height, getEditingBounds(node, stage, mountedCards().get(node.id)))
    zoom.value = viewport.zoom
    panX.value = viewport.panX
    panY.value = viewport.panY
  }

  return { syncCanvasViewport, recenterCanvasFromMinimap, applyCanvasZoom, handleCanvasWheel, setZoom, zoomBy, resetZoom, fitCanvas, centerCanvasOnNodes, centerCanvasOnNode }
}
