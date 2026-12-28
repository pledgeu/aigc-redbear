/** Node duplication/grouping/layout. Persistence stays at the page boundary. */
import { nextTick, type Ref } from 'vue'
import type { CanvasNode, CanvasEdge } from '../../../entities/canvas/model/types'
import { createId, unique } from './canvas-session'
import { getCanvasNodeSize as getNodeSize } from './canvas-geometry'

type NodeOrganizationOptions = {
  nodes: Ref<CanvasNode[]>
  edges: Ref<CanvasEdge[]>
  selectedNodeId: Ref<string>
  selectedNodeIds: Ref<string[]>
  activeNodePrompt: Ref<string>
  reviewReadOnly: boolean
  getGroupCount: () => number
  commitMutation: () => void
  centerCanvasOnNodes: () => void
  inform: (message: string) => void
}

export const createCanvasNodeOrganization = ({
  nodes, edges, selectedNodeId, selectedNodeIds, activeNodePrompt, reviewReadOnly,
  getGroupCount, commitMutation, centerCanvasOnNodes, inform
}: NodeOrganizationOptions) => {
  const duplicateSelectedNodes = () => {
    const sourceIds = selectedNodeIds.value.length
      ? [...selectedNodeIds.value]
      : selectedNodeId.value ? [selectedNodeId.value] : []
    if (!sourceIds.length) return inform('请先选择需要复制的节点')
    const sourceNodes = nodes.value.filter((node) => sourceIds.includes(node.id))
    if (sourceNodes.some((node) => node.data?.uploadPending || String(node.data?.src || '').startsWith('blob:'))) {
      return inform('所选节点仍含本地素材，请等待上传完成后再复制')
    }
    const idMap = new Map<string, string>()
    const groupIdMap = new Map<string, string>()
    const clones = sourceNodes.map((source) => {
      const copied = JSON.parse(JSON.stringify(source)) as CanvasNode
      const id = createId(source.type)
      idMap.set(source.id, id)
      copied.id = id
      copied.x = source.x + 64
      copied.y = source.y + 64
      copied.name = `${source.name} 副本`
      copied.taskId = undefined
      if (copied.status === 'running' || copied.status === 'uploading') copied.status = 'idle'
      const sourceGroupId = String(source.data?.groupId || '')
      const preservesGroup = sourceGroupId && sourceNodes.filter((node) => String(node.data?.groupId || '') === sourceGroupId).length > 1
      if (preservesGroup && !groupIdMap.has(sourceGroupId)) groupIdMap.set(sourceGroupId, createId('group'))
      copied.data = {
        ...(copied.data || {}),
        createdAt: new Date().toISOString(),
        generationStage: undefined,
        ...(preservesGroup ? {
          groupId: groupIdMap.get(sourceGroupId),
          groupName: `${String(source.data?.groupName || '节点组')} 副本`
        } : { groupId: undefined, groupName: undefined })
      }
      return copied
    })
    const clonedEdges = edges.value
      .filter((edge) => idMap.has(edge.source) && idMap.has(edge.target))
      .map((edge) => ({
        ...JSON.parse(JSON.stringify(edge)),
        id: createId('edge'),
        source: idMap.get(edge.source)!,
        target: idMap.get(edge.target)!
      }))
    nodes.value.push(...clones)
    edges.value.push(...clonedEdges)
    selectedNodeIds.value = clones.map((node) => node.id)
    selectedNodeId.value = clones[clones.length - 1]?.id || ''
    activeNodePrompt.value = clones[clones.length - 1]?.inputs?.prompt || ''
    commitMutation()
  }

  const groupSelectedNodes = () => {
    if (reviewReadOnly) return
    const ids = selectedNodeIds.value.length
      ? [...selectedNodeIds.value]
      : selectedNodeId.value ? [selectedNodeId.value] : []
    if (ids.length < 2) return inform('请至少选择两个节点再组合')
    const groupId = createId('group')
    const groupName = `节点组 ${getGroupCount() + 1}`
    nodes.value.filter((node) => ids.includes(node.id)).forEach((node) => {
      node.data = { ...(node.data || {}), groupId, groupName }
    })
    commitMutation()
  }

  const ungroupSelectedNodes = () => {
    if (reviewReadOnly) return
    const selected = nodes.value.filter((node) => selectedNodeIds.value.includes(node.id) || node.id === selectedNodeId.value)
    const groupIds = unique(selected.map((node) => String(node.data?.groupId || '')).filter(Boolean))
    if (!groupIds.length) return inform('所选节点不在组合中')
    nodes.value.filter((node) => groupIds.includes(String(node.data?.groupId || ''))).forEach((node) => {
      node.data = { ...(node.data || {}), groupId: undefined, groupName: undefined }
    })
    commitMutation()
  }

  const arrangeNodes = (arrangedNodes: CanvasNode[], selectedOnly = false) => {
    if (reviewReadOnly) return
    if (!arrangedNodes.length) return inform('画布中暂无可整理的节点')
    const nodeIds = new Set(arrangedNodes.map((node) => node.id))
    const indegree = new Map(arrangedNodes.map((node) => [node.id, 0]))
    const outgoing = new Map(arrangedNodes.map((node) => [node.id, [] as string[]]))
    edges.value.forEach((edge) => {
      if (!nodeIds.has(edge.source) || !nodeIds.has(edge.target)) return
      indegree.set(edge.target, (indegree.get(edge.target) || 0) + 1)
      outgoing.get(edge.source)?.push(edge.target)
    })
    const level = new Map<string, number>()
    const queue = arrangedNodes.filter((node) => !indegree.get(node.id)).map((node) => node.id)
    queue.forEach((id) => level.set(id, 0))
    while (queue.length) {
      const id = queue.shift()!
      outgoing.get(id)?.forEach((targetId) => {
        level.set(targetId, Math.max(level.get(targetId) || 0, (level.get(id) || 0) + 1))
        indegree.set(targetId, (indegree.get(targetId) || 0) - 1)
        if (!indegree.get(targetId)) queue.push(targetId)
      })
    }
    const fallbackLevel = Math.max(0, ...Array.from(level.values()))
    arrangedNodes.forEach((node) => {
      if (!level.has(node.id)) level.set(node.id, fallbackLevel)
    })
    const columns = new Map<number, CanvasNode[]>()
    arrangedNodes.forEach((node) => {
      const key = level.get(node.id) || 0
      columns.set(key, [...(columns.get(key) || []), node])
    })
    let x = selectedOnly ? Math.min(...arrangedNodes.map((node) => node.x)) : 160
    const startY = selectedOnly ? Math.min(...arrangedNodes.map((node) => node.y)) : 140
    Array.from(columns.entries()).sort(([a], [b]) => a - b).forEach(([, columnNodes]) => {
      let y = startY
      let maxWidth = 0
      columnNodes.forEach((node) => {
        const size = getNodeSize(node)
        node.x = x
        node.y = y
        y += size.height + 130
        maxWidth = Math.max(maxWidth, size.width)
      })
      x += maxWidth + 180
    })
    commitMutation()
    if (!selectedOnly) void nextTick(centerCanvasOnNodes)
  }

  const autoArrangeCanvas = () => arrangeNodes(nodes.value)
  const arrangeSelectedNodes = (layout: 'auto' | 'grid' | 'horizontal' | 'vertical' = 'auto') => {
    const selected = nodes.value.filter((node) => selectedNodeIds.value.includes(node.id))
    if (layout === 'auto') return arrangeNodes(selected, true)
    if (reviewReadOnly) return
    if (!selected.length) return inform('请先选择需要整理的节点')

    const columnCount = layout === 'grid' ? Math.min(3, selected.length)
      : layout === 'horizontal' ? selected.length : 1
    const columnWidths = Array<number>(columnCount).fill(0)
    const rowHeights = Array<number>(Math.ceil(selected.length / columnCount)).fill(0)
    selected.forEach((node, index) => {
      const { width, height } = getNodeSize(node)
      const column = index % columnCount
      const row = Math.floor(index / columnCount)
      columnWidths[column] = Math.max(columnWidths[column], width)
      rowHeights[row] = Math.max(rowHeights[row], height)
    })
    const startX = Math.min(...selected.map((node) => node.x))
    const startY = Math.min(...selected.map((node) => node.y))
    let x = startX
    const columnPositions = columnWidths.map((width) => {
      const position = x
      x += width + 180
      return position
    })
    let y = startY
    const rowPositions = rowHeights.map((height) => {
      const position = y
      y += height + 130
      return position
    })
    selected.forEach((node, index) => {
      node.x = columnPositions[index % columnCount]
      node.y = rowPositions[Math.floor(index / columnCount)]
    })
    commitMutation()
  }

  return { duplicateSelectedNodes, groupSelectedNodes, ungroupSelectedNodes, autoArrangeCanvas, arrangeSelectedNodes }
}
