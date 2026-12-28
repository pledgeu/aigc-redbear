/** Shared ports for image features. No page, authentication or API implementation imports. */
import type { Ref } from 'vue'
import type { CanvasNode, CanvasNodeType, CanvasMediaUpload, CanvasRunNodeResult } from '../../../../entities/canvas/model/types'

export type Persistence = {
  saveCanvasState: () => void
  scheduleRemoteSave: () => void
}
export type ImageIO = {
  fetchImageSourceBlob: (url: string) => Promise<Blob>
  uploadMediaFile: (file: File, node?: CanvasNode) => Promise<CanvasMediaUpload>
  getMediaOutputs: (type: CanvasNodeType, url: string) => CanvasNode['outputs']
}
export type CreateNode = (type: CanvasNodeType, x: number, y: number, extra?: Partial<CanvasNode>) => CanvasNode
export type ImageDialog = {
  visible: boolean
  nodeId: string
  sourceUrl: string
  sourceBlob: Blob | null
  title: string
}
export type SpecializedImageTool = 'upscale' | 'edit-qwen' | 'erase' | 'outpaint' | 'remove-background' | 'layered'
export type ImageToolRequest = {
  derived: CanvasNode
  tool: SpecializedImageTool
  imageBlob: Blob
  maskBlob?: Blob
  lockSource?: Blob
  lockMask?: Blob
  outpaintCanvas?: Record<string, any>
  prompt?: string
  size?: string
  numLayers?: number
}
export type ImageToolResult = {
  model: string
  targetResolution: string
  originalWidth: number
  originalHeight: number
  sourceFidelityRefined: boolean
  elapsedMs: number
  taskResult: CanvasRunNodeResult
}
export type ImageTaskPort = {
  runSpecializedImageTool: (request: ImageToolRequest) => Promise<ImageToolResult>
  setImageFeaturePrompt: (node: CanvasNode, prompt: string) => void
  applySpecializedImageResult: (derived: CanvasNode, source: CanvasNode,
    result: { model: string; elapsedMs: number; taskResult: unknown }, suffix: string,
    processingLabel: string, extraData?: Record<string, any>) => Promise<void>
}
export type ImageTaskOptions = Persistence & Pick<ImageIO, "uploadMediaFile"> & {
  nodes: Ref<CanvasNode[]>
  selectedNodeId: Ref<string>
  activeNodePrompt: Ref<string>
  isSessionActive: () => boolean
  renderPromptEditor: () => void
  buildSaveWorkflowPayload: () => object
  withSubmission: <T>(submit: () => Promise<T>, nodeId: string, beforeSubmissionNode?: CanvasNode) => Promise<T>
  submitImageTool: (body: FormData, key: string) => Promise<{ task_id: string }>
  resumePendingCanvasTasks: () => Promise<unknown> | void
  waitForCanvasRunNodeTask: (taskId: string) => Promise<CanvasRunNodeResult>
  applyGeneratedResultToNode: (node: CanvasNode, result: CanvasRunNodeResult) => Promise<unknown>
}
