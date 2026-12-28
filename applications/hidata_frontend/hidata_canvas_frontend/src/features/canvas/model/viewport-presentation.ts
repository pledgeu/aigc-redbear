/** Read-only viewport, minimap and node presentation derived from shared Canvas refs. */
import { computed } from 'vue'
import type { Ref } from 'vue'
import type { CanvasNode } from '../../../entities/canvas/model/types.ts'
import { clampCanvasZoom, getCanvasNodeSize as getNodeSize } from './canvas-geometry.ts'

type ViewportState = {
  nodes: Ref<CanvasNode[]>
  zoom: Ref<number>
  panX: Ref<number>
  panY: Ref<number>
  canvasViewportSize: Ref<{ width: number; height: number }>
  selectedNodeIds: Ref<string[]>
  isDragging: () => boolean
  getAudioNodeState: (node: CanvasNode) => { playing: boolean }
}

export const createCanvasViewportPresentation = ({
  nodes, zoom, panX, panY, canvasViewportSize, selectedNodeIds, isDragging, getAudioNodeState
}: ViewportState) => {
  const stageStyle = computed(() => {
    // The grid uses the exact same scale and translation as the scene. Do not
    // clamp its spacing independently or it will visibly slip at low zoom.
    const gridSize = 18 * clampCanvasZoom(zoom.value)
    const offsetX = ((panX.value % gridSize) + gridSize) % gridSize
    const offsetY = ((panY.value % gridSize) + gridSize) % gridSize
    return {
      backgroundPosition: `${offsetX}px ${offsetY}px, center top, 0 0`,
      backgroundSize: `${gridSize}px ${gridSize}px, auto, auto`
    }
  })

  // Bound the number of cards remeasured when a position or media size changes.
  // Replacing/reordering the graph rebuilds these buckets in document order.
  const rectangleBatches = computed(() => {
    const batches = []
    const batchSize = 128
    for (let i = 0; i < nodes.value.length; i += batchSize) {
      const batch = nodes.value.slice(i, i + batchSize)
      batches.push(computed(() => batch.filter(node => !node.data?.hiddenFromCanvas).map(node => {
        const { x, y, id, type } = node
        const { width, height } = getNodeSize(node)
        return { node, id, type, left: x, top: y, right: x + width, bottom: y + height }
      })))
    }
    return batches
  })
  const rectangles = computed(() => rectangleBatches.value.flatMap(batch => batch.value))
  const sceneBounds = computed(() => rectangles.value.reduce((bounds, rect) => {
    bounds.minX = Math.min(bounds.minX, rect.left)
    bounds.minY = Math.min(bounds.minY, rect.top)
    bounds.maxX = Math.max(bounds.maxX, rect.right)
    bounds.maxY = Math.max(bounds.maxY, rect.bottom)
    return bounds
  }, { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity }))

  const minimapModel = computed(() => {
    const safeZoom = Math.max(.01, zoom.value)
    const viewport = {
      minX: -panX.value / safeZoom,
      minY: -panY.value / safeZoom,
      maxX: (canvasViewportSize.value.width - panX.value) / safeZoom,
      maxY: (canvasViewportSize.value.height - panY.value) / safeZoom
    }
    const nodeBounds = sceneBounds.value
    const padding = 160
    const minX = Math.min(nodeBounds.minX, viewport.minX) - padding
    const minY = Math.min(nodeBounds.minY, viewport.minY) - padding
    const maxX = Math.max(nodeBounds.maxX, viewport.maxX) + padding
    const maxY = Math.max(nodeBounds.maxY, viewport.maxY) + padding
    return {
      minX,
      minY,
      width: Math.max(1, maxX - minX),
      height: Math.max(1, maxY - minY),
      viewport
    }
  })
  const minimapNodeStyle = (node: CanvasNode) => {
    const bounds = minimapModel.value
    const size = getNodeSize(node)
    return {
      left: `${((node.x - bounds.minX) / bounds.width) * 100}%`,
      top: `${((node.y - bounds.minY) / bounds.height) * 100}%`,
      width: `${Math.max(1.8, (size.width / bounds.width) * 100)}%`,
      height: `${Math.max(2.4, (size.height / bounds.height) * 100)}%`
    }
  }
  const minimapViewportStyle = computed(() => {
    const bounds = minimapModel.value
    const viewport = bounds.viewport
    return {
      left: `${((viewport.minX - bounds.minX) / bounds.width) * 100}%`,
      top: `${((viewport.minY - bounds.minY) / bounds.height) * 100}%`,
      width: `${((viewport.maxX - viewport.minX) / bounds.width) * 100}%`,
      height: `${((viewport.maxY - viewport.minY) / bounds.height) * 100}%`
    }
  })
  const canvasNodeGroups = computed(() => {
    const groups = new Map<string, CanvasNode[]>()
    nodes.value.forEach((node) => {
      const groupId = String(node.data?.groupId || '')
      if (!groupId) return
      const group = groups.get(groupId)
      if (group) group.push(node)
      else groups.set(groupId, [node])
    })
    return Array.from(groups.entries()).map(([id, groupNodes]) => ({
      id,
      name: String(groupNodes[0]?.data?.groupName || '节点组'),
      nodes: groupNodes
    }))
  })
  const getCanvasGroupStyle = (group: { nodes: CanvasNode[] }) => {
    const padding = 42
    const bounds = group.nodes.reduce((result, node) => {
      const size = getNodeSize(node)
      return {
        minX: Math.min(result.minX, node.x),
        minY: Math.min(result.minY, node.y),
        maxX: Math.max(result.maxX, node.x + size.width),
        maxY: Math.max(result.maxY, node.y + size.height)
      }
    }, { minX: Infinity, minY: Infinity, maxX: -Infinity, maxY: -Infinity })
    return {
      left: `${bounds.minX - padding}px`,
      top: `${bounds.minY - padding}px`,
      width: `${bounds.maxX - bounds.minX + padding * 2}px`,
      height: `${bounds.maxY - bounds.minY + padding * 2}px`
    }
  }
  const storyboardGroups = computed(() => ([
    { key: 'scene3d', text: '3D Make', nodes: nodes.value.filter(node => node.type === 'scene3d' && !node.data?.hiddenFromCanvas) },
    { key: 'text', text: '文本', nodes: nodes.value.filter((node) => node.type === 'text' && !node.data?.hiddenFromCanvas) },
    { key: 'image', text: '图片', nodes: nodes.value.filter((node) => node.type === 'image' && !node.data?.hiddenFromCanvas) },
    { key: 'video', text: '视频', nodes: nodes.value.filter((node) => node.type === 'video' && !node.data?.hiddenFromCanvas) },
    { key: 'music', text: '音频', nodes: nodes.value.filter((node) => node.type === 'music' && !node.data?.hiddenFromCanvas) }
  ]).filter((group) => group.nodes.length))
  const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
  const commandKey = isMac ? '⌘' : 'Ctrl'
  const optionKey = isMac ? 'Option' : 'Alt'
  const shortcut = (label: string, keys: string[] = [], gesture = '') => ({ label, keys, gesture })
  const canvasShortcutSections = [
    { title: '创作', items: [
      shortcut('新建节点', ['Tab']),
      shortcut('复制节点与内部连线', [commandKey, 'D']),
      shortcut('组合所选节点', ['G']),
      shortcut('取消组合', ['Shift', 'G']),
      shortcut('框选节点', [], '空白处左键拖动'),
      shortcut('追加框选', ['Shift'], '+ 左键拖动'),
      shortcut('连接节点', [], '输出端口拖至输入端口')
    ] },
    { title: '缩放', items: [
      shortcut('放大 / 缩小', [], '点击底栏 + / −'),
      shortcut('鼠标缩放', [commandKey], '+ 滚轮'),
      shortcut('触控板缩放', [], '双指捏合'),
      shortcut('适应全部节点', ['0']),
      shortcut('恢复 100%', [], '点击底栏缩放百分比')
    ] },
    { title: '移动画布', items: [
      shortcut('临时抓手', ['Space'], '+ 左键拖动'),
      shortcut('鼠标拖动', [], '按住中键拖动'),
      shortcut('上下平移', [], '滚动鼠标滚轮'),
      shortcut('左右平移', ['Shift'], '+ 滚轮'),
      shortcut('触控板平移', [], '双指滑动'),
      shortcut('抓手模式', [], '点击底栏手掌后拖动'),
      shortcut('自动整理', [optionKey, 'Shift', 'F'])
    ] },
    { title: '其他', items: [
      shortcut('撤销', [commandKey, 'Z']),
      shortcut('重做', [commandKey, 'Shift', 'Z']),
      shortcut('搜索节点', [commandKey, 'K']),
      shortcut('删除所选', [], 'Delete / Backspace'),
      shortcut('关闭面板 / 取消操作', ['Esc']),
      shortcut('快捷键说明', ['?'])
    ] }
  ]

  const zoomSliderValue = computed(() => Math.log2(clampCanvasZoom(zoom.value)))
  const zoomPercent = computed(() => `${Math.round(clampCanvasZoom(zoom.value) * 100)}%`)
  const selectedIds = computed(() => new Set(selectedNodeIds.value))

  const getNodeStyle = (node: CanvasNode) => ({
    position: 'absolute' as const,
    left: '0',
    top: '0',
    transform: `translate3d(${node.x}px, ${node.y}px, 0)`,
    // Each node owns one stacking context. The selected node brings its
    // complete UI (media, prompt editor and menus) above every idle node.
    zIndex: isDragging() && selectedIds.value.has(node.id)
      ? 220
      : selectedIds.value.has(node.id)
        ? 210
        : 10
  })

  const getMediaNodeShellStyle = (node: CanvasNode) => {
    if (node.type !== 'image' && node.type !== 'video' && node.type !== 'scene3d' && !(node.type === 'text' && node.config?.output_mode === 'scene3d')) return undefined
    const size = getNodeSize(node)
    return { width: `${size.width}px`, height: `${size.height}px` }
  }

  const isNodeMediaNearViewport = (node: CanvasNode) => {
    // Native lazy-loading is inconsistent for absolutely positioned media
    // inside a transformed infinite canvas. Avoid creating the media element
    // at all until its card is within roughly one screen of the viewport.
    // Keep an audio element mounted while it is playing, even if the user
    // temporarily pans away from its node.
    if (
      node.type === 'music'
      && getAudioNodeState(node).playing
    ) return true
    const safeZoom = Math.max(.01, zoom.value)
    // Keep one modest look-ahead area instead of mounting media almost two
    // screens away.  Old workflows can contain dozens of large assets; a
    // 900px margin made their thumbnail requests compete with the cards the
    // user can actually see during the first paint.
    const viewportWidth = canvasViewportSize.value.width
    const viewportHeight = canvasViewportSize.value.height
    const preloadMarginPx = Math.min(
      480,
      Math.max(240, Math.min(viewportWidth, viewportHeight) * .6)
    )
    const preloadMargin = preloadMarginPx / safeZoom
    const size = getNodeSize(node)
    const viewportMinX = -panX.value / safeZoom - preloadMargin
    const viewportMinY = -panY.value / safeZoom - preloadMargin
    const viewportMaxX = (
      canvasViewportSize.value.width - panX.value
    ) / safeZoom + preloadMargin
    const viewportMaxY = (
      canvasViewportSize.value.height - panY.value
    ) / safeZoom + preloadMargin
    return (
      node.x + size.width >= viewportMinX
      && node.y + size.height >= viewportMinY
      && node.x <= viewportMaxX
      && node.y <= viewportMaxY
    )
  }

  const visibleCanvasNodes = computed<CanvasNode[]>((previous) => {
    const width = canvasViewportSize.value.width
    const height = canvasViewportSize.value.height
    if (width <= 1 || height <= 1) return rectangles.value.map(rect => rect.node)
    const safeZoom = Math.max(.01, zoom.value)
    const margin = Math.min(640, Math.max(320, Math.min(width, height) * .75)) / safeZoom
    const minX = -panX.value / safeZoom - margin
    const minY = -panY.value / safeZoom - margin
    const maxX = (width - panX.value) / safeZoom + margin
    const maxY = (height - panY.value) / safeZoom + margin
    const selected = selectedIds.value
    const visible: CanvasNode[] = []
    for (const { node, id, type, left, right, top, bottom } of rectangles.value) {
      if ((right >= minX && bottom >= minY && left <= maxX && top <= maxY)
        || selected.has(id) || (type === 'music' && getAudioNodeState(node).playing)) {
        visible.push(node)
      }
    }
    return previous?.length === visible.length && visible.every((node, i) => node === previous[i]) ? previous : visible
  })


  // At 16% a typical 390px card is only 62px wide. Avoid constructing the
  // editor controls for every idle card. Preserve active media and task UI.
  const overview = computed(() => zoom.value <= .16 && visibleCanvasNodes.value.length >= 100)
  const canSimplifyNode = (node: CanvasNode) => overview.value
    && (node.type === 'image' || (node.type === 'text' && !node.config?.output_mode))
    && !selectedIds.value.has(node.id) && !node.data?.uploadPending
    && (node.status === 'idle' || node.status === 'succeeded')
  const overviewNodeSize = (node: CanvasNode) => {
    const size = getNodeSize(node)
    return { width: `${size.width}px`, height: `${size.height}px` }
  }

  return {
    canvasOverview: overview,
    canSimplifyNode,
    overviewNodeSize,
    selectedIds,
    stageStyle,
    minimapModel,
    minimapNodeStyle,
    minimapViewportStyle,
    canvasNodeGroups,
    getCanvasGroupStyle,
    storyboardGroups,
    canvasShortcutSections,
    zoomSliderValue,
    zoomPercent,
    getNodeStyle,
    getMediaNodeShellStyle,
    isNodeMediaNearViewport,
    visibleCanvasNodes
  }
}
