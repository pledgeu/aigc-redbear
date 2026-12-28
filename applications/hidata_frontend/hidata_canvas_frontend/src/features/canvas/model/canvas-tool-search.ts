import { computed, nextTick, type Ref } from 'vue'
import type { CanvasNode, CanvasNodeType, CanvasTool } from '../../../entities/canvas/model/types'
import { nodeDefinitions } from './generation-catalog'
import type { CanvasSearchScope } from './optional-modules'

export const canvasSearchScopeOptions: Array<{ key: CanvasSearchScope; text: string }> = [
  { key: 'all', text: '全部字段' },
  { key: 'name', text: '名称' },
  { key: 'prompt', text: 'Prompt' }
]
export const canvasSearchTypeOptions: Array<{ key: 'all' | CanvasNodeType; text: string }> = [
  { key: 'all', text: '全部' },
  { key: 'image', text: '图片' },
  { key: 'video', text: '视频' },
  { key: 'text', text: '文本' },
  { key: 'scene3d', text: '3D Make' },
  { key: 'music', text: '音频' }
]

// Toolbar tool switching and the canvas node search panel.

export const createCanvasToolSearch = (options: {
  nodes: Ref<CanvasNode[]>
  activeTool: Ref<CanvasTool>
  canvasToolQuery: Ref<string>
  canvasToolSearchScope: Ref<CanvasSearchScope>
  canvasToolTypeFilter: Ref<'all' | CanvasNodeType>
  canvasToolActiveIndex: Ref<number>
  canvasToolSearchRef: Ref<HTMLInputElement | undefined>
  selectedNodeId: Ref<string>
  selectedNodeIds: Ref<string[]>
  selectedEdgeId: Ref<string>
  activeNodePrompt: Ref<string>
  centerCanvasOnNode: (nodeId: string) => void
}) => {
  const {
    nodes,
    activeTool,
    canvasToolQuery,
    canvasToolSearchScope,
    canvasToolTypeFilter,
    canvasToolActiveIndex,
    canvasToolSearchRef,
    selectedNodeId,
    selectedNodeIds,
    selectedEdgeId,
    activeNodePrompt,
    centerCanvasOnNode
  } = options

  const canvasToolSearchResults = computed(() => {
    const keyword = canvasToolQuery.value.trim().toLocaleLowerCase()
    const records = nodes.value.filter((node) => {
      if (node.data?.hiddenFromCanvas) return false
      if (canvasToolTypeFilter.value !== 'all' && node.type !== canvasToolTypeFilter.value) return false
      if (!keyword) return true
      const name = `${node.name} ${nodeDefinitions[node.type]?.name || node.type}`.toLocaleLowerCase()
      const prompt = `${node.inputs?.prompt || ''} ${node.outputText || ''}`.toLocaleLowerCase()
      if (canvasToolSearchScope.value === 'name') return name.includes(keyword)
      if (canvasToolSearchScope.value === 'prompt') return prompt.includes(keyword)
      return `${name} ${prompt}`.includes(keyword)
    })
    return records.slice(0, 20)
  })

  const setTool = async (tool: CanvasTool) => {
    activeTool.value = activeTool.value === tool ? 'select' : tool
    if (activeTool.value === 'search') {
      await nextTick()
      canvasToolSearchRef.value?.focus()
    }
  }

  const closeCanvasToolPanel = () => {
    activeTool.value = 'select'
  }

  const focusCanvasToolNode = (node: CanvasNode) => {
    selectedNodeId.value = node.id
    selectedNodeIds.value = [node.id]
    selectedEdgeId.value = ''
    activeNodePrompt.value = String(node.inputs?.prompt || '')
    centerCanvasOnNode(node.id)
    closeCanvasToolPanel()
  }

  const canvasSearchNodeSummary = (node: CanvasNode) => String(
    node.inputs?.prompt || node.outputText || nodeDefinitions[node.type]?.name || node.type
  ).slice(0, 72)

  const handleCanvasSearchKeydown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      event.preventDefault()
      closeCanvasToolPanel()
      return
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const count = canvasToolSearchResults.value.length
      if (!count) return
      const direction = event.key === 'ArrowDown' ? 1 : -1
      canvasToolActiveIndex.value = (canvasToolActiveIndex.value + direction + count) % count
      return
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      const node = canvasToolSearchResults.value[canvasToolActiveIndex.value]
      if (node) focusCanvasToolNode(node)
    }
  }

  return {
    canvasToolSearchResults,
    setTool,
    closeCanvasToolPanel,
    focusCanvasToolNode,
    canvasSearchNodeSummary,
    handleCanvasSearchKeydown
  }
}
