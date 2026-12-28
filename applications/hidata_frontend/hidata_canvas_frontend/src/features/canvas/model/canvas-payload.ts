import type {
  CanvasEdge,
  CanvasNode,
} from "../../../entities/canvas/model/types";
import type {
  CanvasEdgeRequest,
  CanvasNodeRequest,
} from "@hidata/frontend-sdk/api";
import { persistableCanvasOutputUrl } from "./canvas-persistence";

type CanvasReferenceRole =
  "first_frame" | "last_frame" | "reference_image" | "reference_video";

type VideoReferencePayload = {
  reference_images?: string[];
  reference_image_roles?: Array<{
    url: string;
    role: string;
  }>;
};

type RunPayloadContext = {
  canvasId?: string;
  title: string;
  zoom: number;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  buildNodeExecutionInputs: (node: CanvasNode) => Record<string, any>;
  getVideoEffectiveMode: (node: CanvasNode) => string;
  buildVideoReferencePayload: (node: CanvasNode) => VideoReferencePayload;
};

type SavePayloadContext = {
  canvasId?: string;
  title: string;
  selectedNodeId?: string;
  zoom: number;
  panX: number;
  panY: number;
  nodes: CanvasNode[];
  edges: CanvasEdge[];
  persistableNode: (node: CanvasNode) => CanvasNodeRequest;
};

export const buildCanvasRunNodePayload = (
  sourceNode: CanvasNode,
  context: RunPayloadContext,
) => ({
  id: context.canvasId || undefined,
  title: context.title || "未命名画布",
  node_id: sourceNode.id,
  selected_node_id: sourceNode.id,
  zoom: context.zoom,
  inputs: {},
  nodes: context.nodes.map((node) => {
    const videoMode =
      node.type === "video" ? context.getVideoEffectiveMode(node) : undefined;
    const references =
      node.id === sourceNode.id &&
      node.type === "video" &&
      node.config.model !== "video-subtitle-erase"
        ? context.buildVideoReferencePayload(node)
        : {};
    return {
      id: node.id,
      type: node.type,
      title: node.name,
      name: node.name,
      x: node.x,
      y: node.y,
      inputs:
        node.id === sourceNode.id
          ? context.buildNodeExecutionInputs(node)
          : node.inputs,
      outputs: {
        ...(node.outputs || {}),
        ...(Number(node.data?.fileId) > 0
          ? { file_id: Number(node.data?.fileId) }
          : {}),
      },
      input_ports: node.inputPorts,
      output_ports: node.outputPorts,
      config: node.config,
      ...(node.data?.subtitleRepair || node.data?.subtitleMaskSourceId
        ? { data: node.data }
        : {}),
      model: node.config.model,
      ratio: node.config.ratio,
      resolution: node.config.resolution,
      duration: Number(node.config.duration),
      frame_rate: Number(node.config.frame_rate || 24),
      generate_audio:
        node.type === "video"
          ? node.config.generate_audio !== false
          : undefined,
      imageSize: node.type === "image" ? node.config.resolution : undefined,
      videoModel: node.type === "video" ? node.config.model : undefined,
      generation_mode: videoMode || node.config.generation_mode,
      image_mode: videoMode,
      reference_images: references.reference_images,
      reference_image_roles: references.reference_image_roles as
        | Array<{
            url: string;
            role: CanvasReferenceRole;
          }>
        | undefined,
      imageEditMode: node.config.imageEditMode,
      status: node.status,
      // Browser-local blob/data URLs are valid for previews only. Sending
      // them in a run request makes the backend reject the entire canvas,
      // including unrelated text nodes, during media URL validation.
      outputUrl: persistableCanvasOutputUrl(node.outputUrl),
      outputText: node.outputText,
    };
  }),
  edges: context.edges.map((edge) => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    from: edge.source,
    to: edge.target,
    source_output: edge.sourceOutput,
    target_input: edge.targetInput,
  })),
  viewport: {
    x: 0,
    y: 0,
    zoom: context.zoom,
  },
});

export const buildCanvasSavePayload = (context: SavePayloadContext) => ({
  id: context.canvasId || undefined,
  title: context.title || "未命名画布",
  selected_node_id: context.selectedNodeId || undefined,
  zoom: context.zoom,
  nodes: context.nodes.map(context.persistableNode),
  edges: context.edges.map((edge): CanvasEdgeRequest => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    sourceOutput: edge.sourceOutput,
    targetInput: edge.targetInput,
  })),
  viewport: {
    x: context.panX,
    y: context.panY,
    zoom: context.zoom,
  },
});
