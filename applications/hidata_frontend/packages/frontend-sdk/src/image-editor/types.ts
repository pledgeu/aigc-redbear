export type EditorTool = 'move' | 'crop' | 'scale' | 'brush' | 'text' | 'number' | 'arrow' | 'shape' | 'rect' | 'circle'

export type ImageEditorProps = {
  sourceUrl: string
  sourceBlob?: Blob | null
  title?: string
  initialTool?: EditorTool
  textEditCost?: number
  theme?: 'dark' | 'light'
  showSpecialTools?: boolean
  savingExternally?: boolean
  saveError?: string
  saveLabel?: string
}

export type ImageEditorResult = { blob: Blob; width: number; height: number }
export type ImageEditorSpecialTool = 'redraw' | 'erase' | 'outpaint'
