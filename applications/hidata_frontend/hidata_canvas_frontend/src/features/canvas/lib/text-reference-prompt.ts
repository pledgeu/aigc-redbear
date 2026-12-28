import type { CanvasNode } from '../../../entities/canvas/model/types'

/** Follow source edits only while the downstream draft is still auto-filled. */
export const syncInheritedTextPrompt = (node: CanvasNode, reference: string) => {
  const current = String(node.data?.promptDraft ?? node.inputs.prompt ?? '')
  const inherited = node.data?.inheritedTextPrompt
  const managed = typeof inherited === 'string'
    ? current === inherited
    : Boolean(reference) && (!current || current === reference)
  if (!managed) return false
  node.data = { ...node.data, inheritedTextPrompt: reference, promptDraft: reference }
  node.inputs.prompt = reference
  return current !== reference
}

/** Compose references at submission time without changing the user's draft. */
export const composeTextReferencePrompt = (instruction: string, documents: string[]) => {
  const references = [...new Set(documents.map(text => text.trim()).filter(Boolean))]
    .filter(text => text !== instruction.trim())
  if (!references.length) return instruction
  return `参考正文：\n${references.join('\n\n---\n\n')}\n\n本次要求：\n${instruction}`
}
