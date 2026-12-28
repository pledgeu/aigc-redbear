/** DOM lookup and caret/token offsets without owning editor or selection state. */
import { readPromptFromEditorNode } from '../model/prompt-document.ts'

export const findPromptEditor = (
  selectedId: string,
  editorRef: HTMLElement | HTMLElement[] | null
): HTMLElement | null => {
  if (selectedId) {
    const selectedEditor = document.querySelector<HTMLElement>(
      `.canvas-prompt-rich-editor[data-prompt-node-id="${CSS.escape(selectedId)}"]`
    )
    if (selectedEditor?.isConnected) return selectedEditor
  }
  const value = editorRef
  if (Array.isArray(value)) {
    return value.find((item) => item instanceof HTMLElement && item.isConnected) || null
  }
  return value instanceof HTMLElement ? value : null
}

export const readPromptSelectionOffset = (
  editor: HTMLElement | null,
  fallbackOffset: number,
  boundary: 'start' | 'end' = 'start'
) => {
  const selection = window.getSelection()
  if (!editor || !selection || selection.rangeCount === 0) return fallbackOffset
  const range = selection.getRangeAt(0)
  if (!editor.contains(range.startContainer)) return fallbackOffset
  const before = range.cloneRange()
  before.selectNodeContents(editor)
  if (boundary === 'end') before.setEnd(range.endContainer, range.endOffset)
  else before.setEnd(range.startContainer, range.startOffset)
  const box = document.createElement('div')
  box.appendChild(before.cloneContents())
  return readPromptFromEditorNode(box).length
}

export const placePromptCaret = (
  editor: HTMLElement | null,
  offset: number
) => {
  if (!editor) return
  const selection = window.getSelection()
  if (!selection) return
  const range = document.createRange()
  let remaining = Math.max(0, offset)
  let placed = false

  const walk = (node: Node) => {
    if (placed) return
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.textContent || ''
      if (remaining <= text.length) {
        range.setStart(node, remaining)
        range.collapse(true)
        placed = true
      } else {
        remaining -= text.length
      }
      return
    }
    if (!(node instanceof HTMLElement)) return
    if (node.matches('.canvas-prompt-mention, .canvas-prompt-command, .canvas-prompt-skill')) {
      const tokenLength = (node.dataset.token || '').length
      if (remaining <= tokenLength) {
        if (remaining === 0) range.setStartBefore(node)
        else range.setStartAfter(node)
        range.collapse(true)
        placed = true
      } else {
        remaining -= tokenLength
      }
      return
    }
    if (node.tagName === 'BR') {
      if (remaining <= 1) {
        if (remaining === 0) range.setStartBefore(node)
        else range.setStartAfter(node)
        range.collapse(true)
        placed = true
      } else {
        remaining -= 1
      }
      return
    }
    Array.from(node.childNodes || []).forEach(walk)
  }

  Array.from(editor.childNodes || []).forEach(walk)
  if (!placed) {
    range.selectNodeContents(editor)
    range.collapse(false)
  }
  selection.removeAllRanges()
  selection.addRange(range)
}
