import { isMaterialMedia, materialMediaUrl } from './materialMedia.ts'
import type { HomeMaterial } from './materialCatalog'
export type CaseProcessNode = {
  id: string; name: string; kind: 'image' | 'video' | 'audio' | 'text'; prompt: string
  parameters: Record<string, string>; image: string; isResult: boolean; missingMedia: boolean
}
export type CaseProcess = {
  version: number; caseId: string; evidence: 'canvas' | 'generation' | 'unavailable' | 'editorial'
  note: string; nodes: CaseProcessNode[]; edges: {source: string; target: string}[]
}
// A finished work is not its own reference. Only complete upstream records can
// offer “做同款”; a prompt or a placeholder on its own is not enough.
export function canRemixCase(process?: CaseProcess): boolean {
  if (!process || !['canvas', 'generation'].includes(process.evidence)) return false
  const result = process.nodes.find(node => node.isResult)
  if (!result) return false
  const upstream = new Set<string>()
  const pending = process.edges.filter(edge => edge.target === result.id).map(edge => edge.source)
  while (pending.length) {
    const id = pending.pop()!
    if (id === result.id) return false
    if (upstream.has(id)) continue
    upstream.add(id)
    pending.push(...process.edges.filter(edge => edge.target === id).map(edge => edge.source))
  }
  const references = process.nodes.filter(node => upstream.has(node.id))
  if (references.length !== upstream.size) return false
  const media = references.filter(node => node.kind !== 'text')
  return media.some(node => node.kind === 'image' && !!node.image && !node.missingMedia)
    && media.every(node => !!node.image && !node.missingMedia)
    && !!(result.prompt.trim() || references.find(node => node.kind === 'text' && node.prompt.trim()))
}
export function orderHomeCases(items: HomeMaterial[]): HomeMaterial[] {
  const cases = items.filter(item => item.category !== '测试素材')
  const images = cases.filter(item => item.mediaType !== 'video')
  // Curated video covers appear among the first rows, without duplicating the
  // same work from different source accounts or crowding out product images.
  const videos = cases.filter(item => item.mediaType === 'video')
    .sort((a, b) => (a.showcaseRank ?? Number.MAX_SAFE_INTEGER) - (b.showcaseRank ?? Number.MAX_SAFE_INTEGER))
  const result: HomeMaterial[] = []
  let i = 0, v = 0
  while (i < images.length || v < videos.length) {
    result.push(...images.slice(i, i + 5)); i += 5
    if (v < videos.length) result.push(videos[v++]!)
  }
  return result
}
export function isMilitaryCase(item: HomeMaterial): boolean {
  return item.category.startsWith('军事')
}
export function validateCaseProcess(value: unknown, caseId: string): value is CaseProcess {
  const data = value as CaseProcess | undefined
  if (!data || data.caseId !== caseId || !['canvas', 'generation', 'unavailable'].includes(data.evidence)
    || typeof data.note !== 'string' || !Array.isArray(data.nodes) || !data.nodes.length || data.nodes.length > 24 || !Array.isArray(data.edges)) return false
  if (data.nodes.some(n => !n || typeof n !== 'object')) return false
  const ids = new Set(data.nodes.map(n => n.id))
  return ids.size === data.nodes.length && data.nodes.every(n => typeof n.id === 'string' && typeof n.name === 'string'
    && typeof n.prompt === 'string' && ['image', 'video', 'audio', 'text'].includes(n.kind)
    && n.parameters && typeof n.parameters === 'object' && Object.values(n.parameters).every(v => typeof v === 'string')
    && typeof n.image === 'string' && (!n.image || (isMaterialMedia(n.image, 'previews') && n.image.endsWith('.webp'))))
    && data.edges.every(e => e && ids.has(e.source) && ids.has(e.target) && e.source !== e.target)
}
export async function loadCaseProcess(item: HomeMaterial, signal: AbortSignal): Promise<CaseProcess> {
  if (!/^(team|pre)-\d+$/.test(item.id)) return {
    version: 1, caseId: item.id, evidence: item.prompt ? 'editorial' : 'unavailable',
    note: item.prompt ? '编辑精选提供参考提示词，供学习与调整；未附带原始制作画布。' : '此案例未附带原始制作记录。',
    nodes: [{ id:'result', name:item.title, kind:item.mediaType || 'image', prompt:item.prompt,
      parameters:{}, image:item.image, isResult:true, missingMedia:false }], edges:[]
  }
  const response = await fetch(`${import.meta.env.BASE_URL}materials/processes/${item.id}.json`, { signal })
  if (!response.ok) throw new Error('制作过程暂时无法加载，请重试')
  const data: unknown = await response.json()
  if (!validateCaseProcess(data, item.id)) throw new Error('制作记录格式不完整，请重试')
  return { ...data, nodes: data.nodes.map(node => ({ ...node, image: node.image ? materialMediaUrl(node.image) : '' })) }
}
export function layoutCaseNodes(process: CaseProcess) {
  const levels = new Map<string, number>()
  const pending = new Set(process.nodes.map(n => n.id))
  for (let pass = 0; pass < process.nodes.length; pass++) {
    for (const id of pending) {
      const parents = process.edges.filter(e => e.target === id).map(e => e.source)
      if (parents.every(parent => levels.has(parent))) {
        levels.set(id, parents.length ? Math.max(...parents.map(parent => levels.get(parent)!)) + 1 : 0)
        pending.delete(id)
      }
    }
  }
  // Cyclic legacy graphs remain visible without looping or dropping nodes.
  for (const id of pending) levels.set(id, 0)
  const rows = new Map<number, number>()
  return process.nodes.map(node => {
    const level = levels.get(node.id) || 0, row = rows.get(level) || 0
    rows.set(level, row + 1)
    return { ...node, x: 28 + level * 240, y: 32 + row * 204 }
  })
}
