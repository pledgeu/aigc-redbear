import type { DefineComponent } from 'vue'
import type { ImageEditorProps, ImageEditorResult, ImageEditorSpecialTool } from './types'

export type { EditorTool, ImageEditorProps, ImageEditorResult, ImageEditorSpecialTool } from './types'

declare const ImageEditorModal: DefineComponent<ImageEditorProps & {
  onClose?: () => void
  onSave?: (payload: ImageEditorResult) => void
  onOpenSpecialTool?: (tool: ImageEditorSpecialTool) => void
}>

export default ImageEditorModal
