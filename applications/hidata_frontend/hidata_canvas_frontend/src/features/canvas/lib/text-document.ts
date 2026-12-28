import { marked, Renderer } from 'marked'
import DOMPurify from 'dompurify'
import type { CanvasNode } from '../../../entities/canvas/model/types'

export const textDocumentContent = (node: CanvasNode): string => String(
  node.outputText ?? node.outputs?.output ?? node.outputs?.prompt_desc ?? node.inputs?.prompt ?? ''
)

// Persist the document separately from the next generation instruction.
export const updateTextDocument = (node: CanvasNode, text: string) => {
  node.outputText = text
  node.outputs = { ...node.outputs, output: text, prompt_desc: text }
}

const documentRenderer = new Renderer()
documentRenderer.checkbox = ({ checked }) => `<span aria-label="${checked ? '已完成' : '未完成'}">${checked ? '☑' : '☐'}</span> `

export const renderTextDocument = (text: string) => DOMPurify.sanitize(
  marked.parse(text, { async: false, breaks: true, gfm: true, renderer: documentRenderer }),
  { FORBID_TAGS: ['img', 'iframe', 'style', 'form', 'input'], FORBID_ATTR: ['style'] }
)
