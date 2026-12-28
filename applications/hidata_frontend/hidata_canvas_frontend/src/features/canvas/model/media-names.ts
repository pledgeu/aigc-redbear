import { PROMPT_MENTION_PATTERN, buildMentionToken, safeMentionLabel } from './prompt-document.ts'

type NamedNode = {
  id: string; type: string; name: string; inputs: Record<string, any>;
  outputs?: Record<string, any>; data?: Record<string, any>; outputUrl?: string
}
const genericNames = new Set(['Image', 'Video', '图片', '视频', '图片节点', '视频节点', '图片生成', '视频生成', '音频', '音频节点', '音乐'])

/** Authored titles win over generated object filenames, including older drafts. */
export const canvasMediaReferenceName = (node: NamedNode) => {
  const authored = node.name && node.name !== node.id && !genericNames.has(node.name)
  return String((authored ? node.name : '') || node.data?.mediaName || node.data?.fileName || node.name || node.id)
}

export const renameCanvasMediaReferences = (nodes: NamedNode[], ids: Set<string>, name: string) => {
  const renameTokens = (value: string) => value.replace(PROMPT_MENTION_PATTERN, (raw, kind, _label, id) => (
    ids.has(id) ? buildMentionToken(kind === '参考视频' ? 'video' : kind === '参考音频' ? 'audio' : 'image', name, id) : raw
  ))
  for (const node of nodes) {
    if (ids.has(node.id)) {
      node.name = name
      if (['image', 'video', 'music', 'audio'].includes(node.type)) node.data = { ...node.data, mediaName: name, fileName: name }
    }
    if (typeof node.inputs.prompt === 'string') node.inputs.prompt = renameTokens(node.inputs.prompt)
    for (const field of ['promptDraft', 'inheritedTextPrompt']) {
      if (typeof node.data?.[field] === 'string') node.data[field] = renameTokens(node.data[field])
    }
  }
}

/** Resolve stale token labels by stable node identity at submission time too. */
export const refreshCanvasMentionNames = (prompt: string, nodes: NamedNode[]) => prompt.replace(
  PROMPT_MENTION_PATTERN, (raw, kind, _label, id) => {
    const source = nodes.find(node => node.id === id)
    return source ? buildMentionToken(kind === '参考视频' ? 'video' : kind === '参考音频' ? 'audio' : 'image', safeMentionLabel(canvasMediaReferenceName(source)), id) : raw
  }
)
