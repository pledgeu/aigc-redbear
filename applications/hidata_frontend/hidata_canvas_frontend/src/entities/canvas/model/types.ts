export type CanvasTool =
  | 'select'
  | 'plugin'
  | 'asset'
  | 'upload'
  | 'search'
  | 'link'
  | 'settings'

export type CanvasNodeType =
  | 'text'
  | 'scene3d'
  | 'image'
  | 'video'
  | 'music'

export type CanvasNodeStatus =
  | 'idle'
  | 'uploading'
  | 'running'
  | 'succeeded'
  | 'failed'

export type AutoSaveStatus =
  | 'saved'
  | 'pending'
  | 'saving'
  | 'local'
  | 'error'

export type CanvasReferenceTaskMode =
  | 'text_generation'
  | 'audio_generation'
  | 'video_edit'

export type CanvasNode = {
  id: string
  type: CanvasNodeType
  name: string
  x: number
  y: number
  inputPorts: string[]
  outputPorts: string[]
  inputs: Record<string, any>
  outputs: Record<string, any>
  config: Record<string, any>
  status: CanvasNodeStatus
  error?: string
  outputUrl?: string
  outputText?: string
  taskId?: string
  data?: Record<string, any>
}

export type CanvasEdge = {
  id: string
  source: string
  target: string
  sourceOutput: string
  targetInput: string
}

export type CanvasWorkflow = {
  save_view_supported?: boolean
  revision?: number
  save_merge_supported?: boolean
  save_epoch?: string
  save_tokens?: Record<string, { token: string; groups: Record<string, string> }>
  title_token?: string
  save_conflicts?: Array<{ node_id: string; fields: string[] }>
  conflict_revision_id?: number
  save_delta_supported?: boolean
  id?: string | number
  title?: string
  nodes?: unknown[]
  edges?: CanvasEdge[]
  selected_node_id?: string
  zoom?: number
  viewport?: {
    x?: number
    y?: number
    panX?: number
    panY?: number
    zoom?: number
  }
}

export type CanvasRunNodeResult = {
  prompt?: string
  status?: string
  task_id?: string
  workflow_id?: string
  canvas_id?: string
  remaining_point?: number
  credit_cost?: number
  quoted_point?: number
  output_url?: string
  image_url?: string
  video_url?: string
  audio_url?: string
  output_text?: string
  file_name?: string
  file_size?: number
  created_at?: string
  generation_stage?: 'queued' | 'provider' | 'recovering' | 'persisting' | 'completed' | 'failed' | 'reconciliation_required'
  reconciliation_manual_required?: boolean
  failure_terminal?: boolean
  progress?: number
  queue_wait_seconds?: number
  next_retry_at?: string | null
  retry_after_ms?: number | null
  error?: string
  outputs?: Record<string, any>
}

export type CanvasMediaUpload = {
  url: string
  key: string
  file_id: number
  media_type: 'image' | 'video' | 'audio'
  content_type: string
  filename: string
  size: number
  duration?: number
}


/** Canonical domain document; UI retains workflow terminology internally. */
export type CanvasDocument = CanvasWorkflow & { revision?: number };
export type CanvasDirectUploadSession = { mode: "mock" | "production"; transfer: "browser-direct-to-oss"; method: "PUT"; upload_url: string; object_key: string; upload_token: string; expires_in: number; required_headers: Record<string,string> };
