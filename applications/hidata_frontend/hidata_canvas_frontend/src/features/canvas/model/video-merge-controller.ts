export { isVideoMergeResult } from './media-presentation'
import {
  computed,
  ref
} from 'vue'

import type {
  CanvasEdge,
  CanvasNode
} from '../../../entities/canvas/model/types'
import {
  authFetch,
  hasAuthSession
} from '../../../shared/api/auth'
import {
  getNodeOutputUrl,
  isVideoMergeResult
} from './media-presentation'

export type VideoMergePickerState = {
  visible: boolean
  busy: boolean
  originNodeId: string
  resultNodeId: string
  selectedNodeIds: string[]
  draggingNodeId: string
  error: string
}

type NodeSize = {
  width: number
  height: number
}

type VideoMergeControllerOptions = {
  getNodes: () => CanvasNode[]
  getEdges: () => CanvasEdge[]
  setEdges: (edges: CanvasEdge[]) => void
  createVideoNode: (
    x: number,
    y: number,
    extra: Partial<CanvasNode>
  ) => CanvasNode
  getNodeSize: (node: CanvasNode) => NodeSize
  propagateDataToNode: (nodeId: string) => void
  readApiResponse: (response: Response) => Promise<any>
  closeConfigurationMenus: () => void
  selectResultNode: (node: CanvasNode) => void
  saveLocalState: () => void
  scheduleRemoteSave: () => void
  notify: (message: string) => void
  goToLogin: () => void
}

const emptyPickerState = (): VideoMergePickerState => ({
  visible: false,
  busy: false,
  originNodeId: '',
  resultNodeId: '',
  selectedNodeIds: [],
  draggingNodeId: '',
  error: ''
})

const createId = (prefix: string) => {
  if (
    typeof crypto !== 'undefined'
    && 'randomUUID' in crypto
  ) {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return (
    `${prefix}-${Date.now()}-`
    + Math.random().toString(16).slice(2)
  )
}

const unique = <T>(
  values: T[]
) => Array.from(new Set(values))

const isPersistentVideoUrl = (
  value: unknown
) => {
  const url = String(value || '').trim()
  return Boolean(
    url
    && !url.startsWith('blob:')
    && !url.startsWith('data:')
  )
}

export const getVideoMergeSourceUrl = (
  node: CanvasNode
) => {
  const candidates = [
    node.outputs?.video_url,
    node.outputUrl,
    node.data?.src,
    node.outputs?.output,
    // Older Canvas snapshots may contain an expiring provider/OSS URL.
    // Keep it as a compatibility fallback, never as the preferred source.
    node.outputs?.oss_url
  ].map((value) => String(value || '').trim())
    .filter(isPersistentVideoUrl)

  const clientAccessUrl = candidates.find((url) => (
    url.includes('/api/upload/content/')
  ))
  if (clientAccessUrl) return clientAccessUrl

  const fileId = Number(
    node.outputs?.file_id
    || node.data?.fileId
    || node.data?.file_id
    || 0
  )
  if (Number.isInteger(fileId) && fileId > 0) {
    return `/api/upload/content/${fileId}`
  }

  return candidates[0] || ''
}

export const getVideoMergeSourceIds = (
  node: CanvasNode
) => {
  const value = (
    node.data?.sourceNodeIds
    || node.data?.generatedFrom
    || node.inputs?.source_node_ids
    || []
  )
  return unique(
    (Array.isArray(value) ? value : [value])
      .map((item) => String(item || ''))
      .filter(Boolean)
  )
}

export const createCanvasVideoMergeController = (
  options: VideoMergeControllerOptions
) => {
  const videoMergePicker = ref<VideoMergePickerState>(
    emptyPickerState()
  )

  const isVideoMergeCandidate = (
    node: CanvasNode
  ) => (
    node.type === 'video'
    && node.status !== 'uploading'
    && node.status !== 'running'
    && !node.data?.uploadPending
    && Boolean(getVideoMergeSourceUrl(node))
  )

  const selectedVideoMergeNodes = computed(
    () => videoMergePicker.value.selectedNodeIds
      .map((nodeId) => (
        options.getNodes().find(
          (node) => node.id === nodeId
        )
      ))
      .filter((
        node
      ): node is CanvasNode => Boolean(
        node
        && isVideoMergeCandidate(node)
      ))
  )

  const getVideoMergeOrder = (
    nodeId: string
  ) => {
    const index = (
      videoMergePicker.value
        .selectedNodeIds
        .indexOf(nodeId)
    )
    return index >= 0 ? index + 1 : 0
  }

  const closeVideoMergePicker = () => {
    if (videoMergePicker.value.busy) return
    videoMergePicker.value = emptyPickerState()
  }

  const startVideoMergeSkill = (
    node: CanvasNode
  ) => {
    if (node.type !== 'video') return
    videoMergePicker.value = {
      visible: true,
      busy: false,
      originNodeId: node.id,
      resultNodeId: '',
      selectedNodeIds: (
        isVideoMergeCandidate(node)
          ? [node.id]
          : []
      ),
      draggingNodeId: '',
      error: ''
    }
    options.closeConfigurationMenus()
  }

  const editVideoMergeResult = (
    node: CanvasNode
  ) => {
    if (!isVideoMergeResult(node)) return
    const selectedNodeIds = (
      getVideoMergeSourceIds(node)
        .filter((nodeId) => {
          const source = options.getNodes().find(
            (item) => item.id === nodeId
          )
          return Boolean(
            source
            && isVideoMergeCandidate(source)
          )
        })
    )
    if (selectedNodeIds.length < 2) {
      options.notify(
        '部分来源视频已被删除，无法重新编辑本次合并'
      )
      return
    }
    videoMergePicker.value = {
      visible: true,
      busy: false,
      originNodeId: selectedNodeIds[0],
      resultNodeId: node.id,
      selectedNodeIds,
      draggingNodeId: '',
      error: ''
    }
    options.closeConfigurationMenus()
  }

  const toggleVideoMergeNode = (
    nodeId: string
  ) => {
    if (
      !videoMergePicker.value.visible
      || videoMergePicker.value.busy
    ) return
    const node = options.getNodes().find(
      (item) => item.id === nodeId
    )
    if (!node || !isVideoMergeCandidate(node)) {
      options.notify(
        node?.type === 'video'
          ? node.status === 'uploading'
            || node.status === 'running'
            || node.data?.uploadPending
            ? '该视频仍在上传或生成，请完成后再合并'
            : '该视频节点还没有可合并的视频'
          : '合并 Skill 只能选择视频节点'
      )
      return
    }
    if (
      videoMergePicker.value.resultNodeId
      === nodeId
    ) {
      options.notify(
        '合成结果节点不能作为自己的来源视频'
      )
      return
    }
    const selected = (
      videoMergePicker.value.selectedNodeIds
    )
    videoMergePicker.value.selectedNodeIds = (
      selected.includes(nodeId)
        ? selected.filter((id) => id !== nodeId)
        : [...selected, nodeId].slice(0, 20)
    )
    videoMergePicker.value.error = ''
  }

  const moveVideoMergeNode = (
    nodeId: string,
    direction: -1 | 1
  ) => {
    const current = [
      ...videoMergePicker.value.selectedNodeIds
    ]
    const index = current.indexOf(nodeId)
    const target = index + direction
    if (
      index < 0
      || target < 0
      || target >= current.length
    ) return
    ;[
      current[index],
      current[target]
    ] = [
      current[target],
      current[index]
    ]
    videoMergePicker.value.selectedNodeIds = (
      current
    )
  }

  const startVideoMergeDrag = (
    nodeId: string
  ) => {
    videoMergePicker.value.draggingNodeId = nodeId
  }

  const dropVideoMergeNode = (
    targetNodeId: string
  ) => {
    const sourceNodeId = (
      videoMergePicker.value.draggingNodeId
    )
    videoMergePicker.value.draggingNodeId = ''
    if (
      !sourceNodeId
      || sourceNodeId === targetNodeId
    ) return
    const current = [
      ...videoMergePicker.value.selectedNodeIds
    ]
    const sourceIndex = (
      current.indexOf(sourceNodeId)
    )
    const targetIndex = (
      current.indexOf(targetNodeId)
    )
    if (
      sourceIndex < 0
      || targetIndex < 0
    ) return
    current.splice(sourceIndex, 1)
    current.splice(targetIndex, 0, sourceNodeId)
    videoMergePicker.value.selectedNodeIds = (
      current
    )
  }

  const getVideoMergeSourceItems = (
    node: CanvasNode
  ) => {
    const snapshots = Array.isArray(
      node.data?.sourceClips
    )
      ? node.data.sourceClips
      : []
    const snapshotMap = new Map(
      snapshots.map((item: any) => [
        String(item?.nodeId || item?.id || ''),
        item
      ])
    )
    const sourceIds = getVideoMergeSourceIds(node)
    const orderedIds = sourceIds.length
      ? sourceIds
      : snapshots
          .map((item: any) => (
            String(item?.nodeId || item?.id || '')
          ))
          .filter(Boolean)
    return orderedIds.map((nodeId, index) => {
      const source = options.getNodes().find(
        (item) => item.id === nodeId
      )
      const snapshot: any = (
        snapshotMap.get(nodeId) || {}
      )
      return {
        nodeId,
        name: String(
          source?.name
          || snapshot.name
          || `视频片段 ${index + 1}`
        ),
        url: String(
          source
            ? getNodeOutputUrl(source)
            : snapshot.url || ''
        ),
        available: Boolean(
          source
          && isVideoMergeCandidate(source)
        )
      }
    })
  }

  const getVideoMergeSourceCount = (
    node: CanvasNode
  ) => (
    getVideoMergeSourceItems(node).length
    || Number(node.data?.sourceCount || 0)
  )

  const formatVideoMergeDuration = (
    node: CanvasNode
  ) => {
    const total = Math.max(
      0,
      Math.floor(
        Number(node.data?.mediaDuration || 0)
      )
    )
    if (!total) return '读取中'
    const minutes = Math.floor(total / 60)
    const seconds = String(total % 60)
      .padStart(2, '0')
    return `${minutes}:${seconds}`
  }

  const getVideoMergeResolutionLabel = (
    node: CanvasNode
  ) => {
    const width = Number(
      node.data?.mediaWidth
      || node.outputs?.width
      || 0
    )
    const height = Number(
      node.data?.mediaHeight
      || node.outputs?.height
      || 0
    )
    return width > 0 && height > 0
      ? `${width} × ${height}`
      : String(node.config?.ratio || '—')
  }

  const mergeSelectedVideoNodes = async () => {
    if (videoMergePicker.value.busy) return
    const selected = selectedVideoMergeNodes.value
    if (selected.length < 2) {
      videoMergePicker.value.error = (
        '请至少选择两个视频节点'
      )
      options.notify(videoMergePicker.value.error)
      return
    }
    if (!hasAuthSession()) {
      options.notify('请先登录后再合并视频')
      options.goToLogin()
      return
    }
    const origin = options.getNodes().find(
      (node) => (
        node.id
        === videoMergePicker.value.originNodeId
      )
    )
    const requestedRatio = String(
      origin?.config.ratio
      || selected[0].config.ratio
      || '16:9'
    )
    const allowedRatios = new Set([
      '9:16',
      '16:9',
      '21:9',
      '3:4',
      '4:3',
      '1:1'
    ])
    const ratio = allowedRatios.has(requestedRatio)
      ? requestedRatio
      : '16:9'
    const videoUrls = selected.map(
      getVideoMergeSourceUrl
    )
    if (videoUrls.some((url) => !url)) {
      videoMergePicker.value.error = (
        '所选视频中存在尚未上传完成或没有有效地址的节点'
      )
      options.notify(videoMergePicker.value.error)
      return
    }

    videoMergePicker.value.busy = true
    videoMergePicker.value.error = ''
    try {
      const response = await authFetch(
        '/api/media/merge-videos',
        {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json'
          },
          body: JSON.stringify({
            video_urls: videoUrls,
            source_node_ids: selected.map(
              (node) => node.id
            ),
            ratio
          })
        }
      )
      const payload = await options.readApiResponse(
        response
      )
      if (
        !response.ok
        || payload.code !== 200
        || !payload.data?.video_url
      ) {
        throw new Error(
          payload.message
          || payload.detail
          || '视频合并失败'
        )
      }

      const sourceNodeIds = selected.map(
        (node) => node.id
      )
      const sourceClips = selected.map(
        (node, index) => ({
          nodeId: node.id,
          name: (
            node.name
            || `视频片段 ${index + 1}`
          ),
          url: videoUrls[index]
        })
      )
      const existingResult = (
        options.getNodes().find(
          (node) => (
            node.id
            === videoMergePicker.value.resultNodeId
          )
        )
      )
      const compositeConfig = {
        model: '',
        ratio,
        resolution: '',
        generation_mode: '',
        generate_audio: false,
        duration: 0,
        frame_rate: 30
      }
      const compositeInputs = {
        operation: 'video_merge',
        video_urls: videoUrls,
        source_node_ids: sourceNodeIds
      }
      const compositeOutputs = {
        video_url: payload.data.video_url,
        output: payload.data.video_url,
        file_id: payload.data.file_id,
        task_id: payload.data.task_id,
        operation: 'video_merge'
      }
      const compositeData = {
        ...(existingResult?.data || {}),
        src: payload.data.video_url,
        fileId: payload.data.file_id,
        mergeSkill: true,
        nodeRole: 'composite_result',
        operation: 'video_merge',
        sourceNodeIds,
        sourceCount: selected.length,
        sourceClips,
        generatedFrom: sourceNodeIds,
        mediaWidth: 0,
        mediaHeight: 0,
        mediaDuration: 0,
        fileSize: 0,
        updatedAt: new Date().toISOString()
      }

      let resultNode: CanvasNode
      if (
        existingResult
        && isVideoMergeResult(existingResult)
      ) {
        resultNode = existingResult
        resultNode.inputs = compositeInputs
        resultNode.outputs = compositeOutputs
        resultNode.config = compositeConfig
        resultNode.outputUrl = payload.data.video_url
        resultNode.taskId = String(
          payload.data.task_id || ''
        )
        resultNode.status = 'succeeded'
        resultNode.error = undefined
        resultNode.data = compositeData
        resultNode.inputPorts = ['video_url']
        resultNode.outputPorts = ['video_url']
        options.setEdges(
          options.getEdges().filter(
            (edge) => edge.target !== resultNode.id
          )
        )
      } else {
        const right = Math.max(
          ...selected.map(
            (node) => (
              node.x
              + options.getNodeSize(node).width
            )
          )
        )
        const top = Math.min(
          ...selected.map((node) => node.y)
        )
        resultNode = options.createVideoNode(
          right + 140,
          top,
          {
            id: createId('video-merge-result'),
            name: '合并视频',
            inputPorts: ['video_url'],
            outputPorts: ['video_url'],
            inputs: compositeInputs,
            outputs: compositeOutputs,
            config: compositeConfig,
            outputUrl: payload.data.video_url,
            taskId: String(
              payload.data.task_id || ''
            ),
            status: 'succeeded',
            data: {
              ...compositeData,
              createdAt: new Date().toISOString()
            }
          }
        )
        options.getNodes().push(resultNode)
      }

      options.setEdges([
        ...options.getEdges(),
        ...selected.map((source) => ({
          id: createId('edge'),
          source: source.id,
          target: resultNode.id,
          sourceOutput: 'video_url',
          targetInput: 'video_url'
        }))
      ])
      options.getEdges()
        .filter(
          (edge) => edge.source === resultNode.id
        )
        .forEach(
          (edge) => (
            options.propagateDataToNode(edge.target)
          )
        )
      options.selectResultNode(resultNode)
      videoMergePicker.value = emptyPickerState()
      options.saveLocalState()
      options.scheduleRemoteSave()
    } catch (error: any) {
      videoMergePicker.value.busy = false
      videoMergePicker.value.error = (
        error.message || '视频合并失败'
      )
      options.notify(videoMergePicker.value.error)
    }
  }

  return {
    videoMergePicker,
    selectedVideoMergeNodes,
    isVideoMergeCandidate,
    isVideoMergeResult,
    getVideoMergeSourceIds,
    getVideoMergeSourceItems,
    getVideoMergeSourceCount,
    formatVideoMergeDuration,
    getVideoMergeResolutionLabel,
    getVideoMergeOrder,
    closeVideoMergePicker,
    startVideoMergeSkill,
    editVideoMergeResult,
    toggleVideoMergeNode,
    moveVideoMergeNode,
    startVideoMergeDrag,
    dropVideoMergeNode,
    mergeSelectedVideoNodes
  }
}
