import type { CanvasNode } from '../../../entities/canvas/model/types'

export const scene3DGenerationKey = (node: CanvasNode) => String(node.taskId || node.outputs.task_id || node.data?.generationRequestKey || '')

export const scene3DSavedVideoKey = (source: CanvasNode, nodes: CanvasNode[]) => {
  const key = scene3DGenerationKey(source)
  if (!key) return ''
  if (source.data?.scene3dVideoGenerationKey === key) return key
  // The film and source are saved as separate nodes. A concurrent generation
  // reconciliation can retain the film while dropping the source's marker.
  // The persisted film is also a durable receipt for this exact generation.
  return nodes.some(node => node.type === 'video'
    && ['success', 'succeeded'].includes(String(node.status))
    && node.data?.generatedFromScene3D === source.id
    && node.data?.generatedFromTask === key
    && Boolean(node.outputUrl || node.outputs.video_url || node.data?.src)) ? key : ''
}
