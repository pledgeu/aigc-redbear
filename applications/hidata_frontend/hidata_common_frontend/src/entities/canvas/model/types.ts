export type CanvasTool =
  "select" | "plugin" | "asset" | "upload" | "search" | "link" | "settings";

export type CanvasNodeType = "text" | "image" | "video" | "music";

export type CanvasNodeStatus =
  "idle" | "uploading" | "running" | "succeeded" | "failed";

export type AutoSaveStatus = "saved" | "pending" | "saving" | "local" | "error";

export type CanvasReferenceTaskMode =
  "text_generation" | "audio_generation" | "video_edit";

export type CanvasNode = {
  id: string;
  type: CanvasNodeType;
  name: string;
  x: number;
  y: number;
  inputPorts: string[];
  outputPorts: string[];
  inputs: Record<string, any>;
  outputs: Record<string, any>;
  config: Record<string, any>;
  status: CanvasNodeStatus;
  error?: string;
  outputUrl?: string;
  outputText?: string;
  taskId?: string;
  data?: Record<string, any>;
};

export type CanvasEdge = {
  id: string;
  source: string;
  target: string;
  sourceOutput: string;
  targetInput: string;
};

export type CanvasDocument = {
  id?: string | number;
  revision?: number;
  title?: string;
  nodes?: unknown[];
  edges?: CanvasEdge[];
  selected_node_id?: string;
  zoom?: number;
  viewport?: {
    x?: number;
    y?: number;
    panX?: number;
    panY?: number;
    zoom?: number;
  };
};

export type CanvasRunNodeResult = {
  status?: string;
  task_id?: string;
  canvas_id?: string;
  remaining_point?: number;
  output_url?: string;
  image_url?: string;
  video_url?: string;
  audio_url?: string;
  output_text?: string;
  generation_stage?:
    | "queued"
    | "provider"
    | "recovering"
    | "persisting"
    | "completed"
    | "failed";
  failure_terminal?: boolean;
  progress?: number;
  queue_wait_seconds?: number;
  error?: string;
  outputs?: Record<string, any>;
};

export type CanvasMediaUpload = {
  url: string;
  key: string;
  file_id: number;
  media_type: "image" | "video" | "audio";
  content_type: string;
  filename: string;
  size: number;
  duration?: number;
};
