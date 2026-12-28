import { isHubModel } from '../../../shared/lib/hub-model.ts'
import { isSubtitleRemovalNode } from './video-subtitle'
import type {
  CanvasEdge,
  CanvasNode
} from '../../../entities/canvas/model/types'
import type {
  SourceCanvasEdgeRequest as CanvasEdgeRequest,
  SourceCanvasNodeRequest as CanvasNodeRequest
} from '@hidata/frontend-sdk/api'
import {
  persistableCanvasOutputUrl
} from './workflow-persistence'

type CanvasReferenceRole =
  | 'first_frame'
  | 'last_frame'
  | 'reference_image'
  | 'reference_video'

type VideoReferencePayload = {
  reference_images?: string[]
  reference_image_roles?: Array<{
    url: string
    role: string
  }>
}

type RunPayloadContext = {
  persistableNode?: (node: CanvasNode) => CanvasNodeRequest
  workflowId?: string
  title: string
  zoom: number
  panX: number
  panY: number
  nodes: CanvasNode[]
  edges: CanvasEdge[]
  buildNodeExecutionInputs: (
    node: CanvasNode
  ) => Record<string, any>
  getVideoEffectiveMode: (
    node: CanvasNode
  ) => string
  buildVideoReferencePayload: (
    node: CanvasNode
  ) => VideoReferencePayload
}

type SavePayloadContext = {
  workflowId?: string
  title: string
  selectedNodeId?: string
  zoom: number
  panX: number
  panY: number
  nodes: CanvasNode[]
  edges: CanvasEdge[]
  persistableNode: (node: CanvasNode) => CanvasNodeRequest
}

export const buildCanvasRunNodePayload = (
  sourceNode: CanvasNode,
  context: RunPayloadContext
) => ({
  id: context.workflowId || undefined,
  title: context.title || '未命名画布',
  node_id: sourceNode.id,
  selected_node_id: sourceNode.id,
  zoom: context.zoom,
  inputs: {},
  nodes: context.nodes.map((node) => {
    const videoMode = node.type === 'video'
      ? context.getVideoEffectiveMode(node)
      : undefined
    const replacement = node.id === sourceNode.id ? node.data?.elementReplacementSource : undefined
    // Replacement inputs already contain ordered roles. Legacy top-level arrays cap at 16.
    const references = (
      !replacement
      && node.id === sourceNode.id
      && node.type === 'video'
    )
      ? context.buildVideoReferencePayload(node)
      : {}
    const inputs = node.id === sourceNode.id ? context.buildNodeExecutionInputs(node) : node.inputs
    const catalogImage = node.id === sourceNode.id && node.type === 'image'
      && isHubModel(node.config.model)
    if (replacement) {
      const images = replacement.images
      const imagesMatch = Array.isArray(images) && images.length > 0
        && images.length === inputs.reference_images?.length
        && images.every((item, index) => item?.url && item.url === inputs.reference_images[index]
          && inputs.reference_image_roles?.[index]?.role === 'reference_image'
          && inputs.reference_image_roles[index].url === item.url)
      const videoMatches = replacement.video?.url && inputs.video_urls?.length === 1
        && inputs.video_urls[0] === replacement.video.url
      const otherMediaEdge = context.edges.some(edge => edge.target === node.id
        && edge.source !== node.data?.elementReplacementOwner
        && ['reference_images', 'video_url', 'image', 'images', 'image_url', 'input', ''].includes(edge.targetInput)
        && context.nodes.some(source => source.id === edge.source && ['image', 'video'].includes(source.type)))
      if (!imagesMatch || !videoMatches || otherMediaEdge) {
        throw new Error('替换素材与生成快照不一致，请从元素替换节点重新生成。')
      }
    }
    // Only the dispatched node is persisted by prepare_generation.
    const persisted = node.id === sourceNode.id ? context.persistableNode?.(node) : undefined
    return {
      ...persisted,
      id: node.id,
      type: node.type,
      title: node.name,
      name: node.name,
      x: node.x,
      y: node.y,
      // The replacement editor leaves frame rate to the selected model. Several
      // reference-video providers reject the generic Canvas default of 24 fps.
      inputs: replacement ? { ...inputs, frame_rate: undefined } : inputs,
      outputs: node.outputs || {},
      input_ports: node.inputPorts,
      output_ports: node.outputPorts,
      config: replacement ? { ...node.config, frame_rate: undefined }
        : catalogImage ? { ...node.config, size: inputs.size } : node.config,
      data: {
        ...(persisted?.data || {}),
        generationRequestKey: node.data?.generationRequestKey,
        ...(isSubtitleRemovalNode(node) ? {
          taskMode: 'video_edit', videoFeatureType: 'subtitle-removal',
          videoFeatureSourceId: node.data?.videoFeatureSourceId,
          subtitleSourceDuration: node.data?.subtitleSourceDuration,
        } : {})
      },
      model: node.config.model,
      ratio: node.config.ratio,
      resolution: node.config.resolution,
      // Video edits that inherit the source duration have no explicit duration.
      duration: node.config.duration == null ? undefined : Number(node.config.duration),
      frame_rate: replacement ? undefined : Number(node.config.frame_rate || 24),
      generate_audio: node.type === 'video'
        ? node.config.generate_audio !== false
        : undefined,
      imageSize: node.type === 'image'
        ? catalogImage ? inputs.size : node.config.resolution
        : undefined,
      videoModel: node.type === 'video'
        ? node.config.model
        : undefined,
      generation_mode: videoMode
        || node.config.generation_mode,
      image_mode: videoMode,
      reference_images: references.reference_images,
      reference_image_roles: references.reference_image_roles as Array<{
        url: string
        role: CanvasReferenceRole
      }> | undefined,
      imageEditMode: node.config.imageEditMode,
      status: node.status,
      // Browser-local blob/data URLs are valid for previews only. Sending
      // them in a run request makes the backend reject the entire workflow,
      // including unrelated text nodes, during media URL validation.
      outputUrl: persistableCanvasOutputUrl(
        node.outputUrl
      ),
      outputText: node.outputText
    }
  }),
  edges: context.edges.map((edge) => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    from: edge.source,
    to: edge.target,
    source_output: edge.sourceOutput,
    // Old replacement nodes used a live video edge. The compatibility backend
    // treats it as the exclusive source of media and drops the numbered images.
    target_input: edge.target === sourceNode.id && edge.source === sourceNode.data?.elementReplacementOwner
      && edge.targetInput === 'video_url' ? 'replacement_source' : edge.targetInput
  })),
  viewport: {
    x: context.panX,
    y: context.panY,
    zoom: context.zoom
  }
})

export const buildCanvasSaveWorkflowPayload = (
  context: SavePayloadContext
) => ({
  id: context.workflowId || undefined,
  title: context.title || '未命名画布',
  selected_node_id: context.selectedNodeId || undefined,
  zoom: context.zoom,
  nodes: context.nodes.map(context.persistableNode),
  edges: context.edges.map((edge): CanvasEdgeRequest => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    sourceOutput: edge.sourceOutput,
    targetInput: edge.targetInput
  })),
  viewport: {
    x: context.panX,
    y: context.panY,
    zoom: context.zoom
  }
})
