import { computed, type Ref } from 'vue'
import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import { createId } from './canvas-session'
import type { CreateNode, Persistence } from './image-tools/types'
import { getNodeOutputUrl } from './media-presentation'

// Route-driven project timeline editor: which node/assets it opens with,
// entering/leaving editor mode, and placing exported cuts on the canvas.

export const createCanvasVideoEditorController = (
  options: Persistence & {
    route: RouteLocationNormalizedLoaded
    router: Router
    reviewReadOnly: boolean
    nodes: Ref<CanvasNode[]>
    selectedNodeId: Ref<string>
    selectedNodeIds: Ref<string[]>
    selectedEdgeId: Ref<string>
    canvasHydrating: Ref<boolean>
    isVideoMergeCandidate: (node: CanvasNode) => boolean
    inform: (message: string) => void
    closeContextMenu: () => void
    closePromptMenus: () => void
    viewportCenterPoint: () => { x: number; y: number }
    createNode: CreateNode
  }
) => {
  const {
    saveCanvasState,
    scheduleRemoteSave,
    route,
    router,
    reviewReadOnly,
    nodes,
    selectedNodeId,
    selectedNodeIds,
    selectedEdgeId,
    canvasHydrating,
    isVideoMergeCandidate,
    inform,
    closeContextMenu,
    closePromptMenus,
    viewportCenterPoint,
    createNode
  } = options

  const routeQueryText = (value: unknown) => (
    Array.isArray(value) ? String(value[0] || '') : String(value || '')
  )
  const isVideoEditorMode = computed(() => (
    !reviewReadOnly &&
    routeQueryText(route.query.mode) === 'editor'
    && routeQueryText(route.query.timeline) === 'project'
  ))
  const videoEditorInitialNodeId = computed(() => (
    routeQueryText(route.query.source)
  ))
  const videoEditorResolvedInitialNodeId = computed(() => {
    const requestedId = videoEditorInitialNodeId.value
    if (requestedId && canvasHydrating.value && !nodes.value.length) {
      return requestedId
    }
    const requested = nodes.value.find((node) => (
      node.id === requestedId
    ))
    if (requested?.type === 'video' && getNodeOutputUrl(requested)) {
      return requested.id
    }
    const selected = nodes.value.find((node) => (
      node.id === selectedNodeId.value
      && node.type === 'video'
      && Boolean(getNodeOutputUrl(node))
    ))
    return selected?.id || nodes.value.find((node) => (
      node.type === 'video' && Boolean(getNodeOutputUrl(node))
    ))?.id || ''
  })
  const videoEditorAssets = computed(() => nodes.value.flatMap((node) => {
    const url = String(getNodeOutputUrl(node) || '')
    if (!url || (node.type !== 'video' && node.type !== 'music')) return []
    return [{
      id: `node-${node.id}`,
      nodeId: node.id,
      name: node.name || (node.type === 'video' ? '视频素材' : '音频素材'),
      kind: node.type === 'video' ? 'video' as const : 'audio' as const,
      url,
      source: node.taskId || node.outputs?.task_id
        ? 'generated' as const
        : 'project' as const,
      duration: Number(
        node.data?.mediaDuration
        || node.outputs?.duration
        || node.config?.duration
        || 0
      ) || undefined
    }]
  }))
  const openVideoEditor = async (source?: CanvasNode) => {
    if (source && (source.type !== 'video' || !getNodeOutputUrl(source))) {
      inform('请先为视频节点添加可用素材')
      return
    }
    closeContextMenu()
    closePromptMenus()
    saveCanvasState()
    await router.replace({
      path: route.path,
      query: {
        ...route.query,
        mode: 'editor',
        timeline: 'project',
        ...(source ? { source: source.id } : {})
      }
    })
  }
  const getPreferredVideoToolSource = () => (
    nodes.value.find((node) => (
      node.id === selectedNodeId.value
      && isVideoMergeCandidate(node)
    ))
    || nodes.value.find(isVideoMergeCandidate)
  )
  const openVideoEditorFromToolbar = () => {
    void openVideoEditor(getPreferredVideoToolSource())
  }
  const closeVideoEditor = async () => {
    const query = { ...route.query }
    delete query.mode
    delete query.timeline
    delete query.source
    await router.replace({ path: route.path, query })
  }
  const handleVideoEditorExported = (result: any) => {
    const url = String(result?.video_url || '')
    if (!url) return
    const point = viewportCenterPoint()
    const node = createNode('video', point.x - 100, point.y - 100, {
      id: createId('video-timeline-result'),
      name: '剪辑成片',
      outputUrl: url,
      outputs: {
        output: url,
        video_url: url,
        task_id: result?.task_id,
        duration: result?.duration,
        operation: 'timeline_edit'
      },
      config: {
        ratio: String(result?.timeline?.ratio || '16:9'),
        frame_rate: Number(result?.timeline?.fps || 30),
        generation_mode: 'timeline_edit',
        duration: Number(result?.duration || 0)
      },
      data: {
        src: url,
        nodeRole: 'composite_result',
        operation: 'timeline_edit',
        timeline: result?.timeline,
        mediaDuration: Number(result?.duration || 0),
        processingLabel: '时间线剪辑'
      },
      status: 'succeeded',
      taskId: result?.task_id
    })
    nodes.value.push(node)
    selectedNodeId.value = node.id
    selectedNodeIds.value = [node.id]
    selectedEdgeId.value = ''
    saveCanvasState()
    scheduleRemoteSave()
  }

  return {
    isVideoEditorMode,
    videoEditorInitialNodeId,
    videoEditorResolvedInitialNodeId,
    videoEditorAssets,
    openVideoEditor,
    openVideoEditorFromToolbar,
    closeVideoEditor,
    handleVideoEditorExported
  }
}
