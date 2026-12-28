import { isMaterialMedia } from './materialMedia.ts'
import type { CanvasMediaUpload, CanvasNode, CanvasDocument } from '../../entities/canvas/model/types'
import type { CanvasRequest } from '@hidata/frontend-sdk/api'
import type { HomeMaterial } from './materialCatalog'
import { canRemixCase, layoutCaseNodes, type CaseProcess } from './caseProcess'

type CopyDependencies = {
  userId: number
  currentUserId: () => number | undefined
  fetchFile: (url: string) => Promise<Blob>
  uploadMedia: (file: File, context: { canvasId: string; nodeId: string; nodeType: string; uploadRecoveryId: string }) => Promise<CanvasMediaUpload>
  saveCanvas: (payload: CanvasRequest) => Promise<CanvasDocument>
  createId: () => string
}
const outputPort = (kind: string) => ({ image:'image_url', video:'video_url', audio:'audio_url', text:'output' }[kind] || 'output')
const inputPort = (kind: string) => ({ image:'reference_images', video:'video_url', audio:'audio_url', text:'prompt' }[kind] || 'prompt')
const configKeys: Record<string,string> = { '画幅比例':'ratio', '尺寸':'size', '分辨率':'resolution', '时长（秒）':'duration', '画质':'quality', '随机种子':'seed', '生成数量':'max_images', '生成模式':'generation_mode', '模型':'model' }

/** One explicit click creates one owned canvas. Retries reuse its identity/files. */
export function createCaseCanvasCopy(process: CaseProcess, title: string, catalog: HomeMaterial[], deps: CopyDependencies) {
  if (!canRemixCase(process)) throw new Error('此案例缺少完整参考文件或提示词，暂不支持复制')
  let canvasId = ""
  const ids = new Map(process.nodes.map(node => [node.id, `node-${deps.createId()}`]))
  const uploaded = new Map<string,CanvasMediaUpload>()
  let pending: Promise<string> | undefined, savedId = ''
  const sources = new Map(process.nodes.filter(node => node.kind !== 'text').map(node => {
    const item = catalog.find(item => item.image === node.image && (item.mediaType || 'image') === node.kind)
    if (!item?.mediaUrl || !isMaterialMedia(item.mediaUrl, 'originals')) {
      throw new Error('案例的参考原文件不完整，暂不支持复制')
    }
    return [node.id, item] as const
  }))
  function checkUser() {
    if (deps.currentUserId() !== deps.userId) throw new Error('登录账号已变化，请重新打开案例后复制')
  }
  async function run(progress: (message: string) => void) {
    checkUser()
    if (savedId) return savedId
    if (!canvasId) {
      const draft = await deps.saveCanvas({ title: `${title} · 同款创作`, nodes: [], edges: [] });
      if (draft.id == null) throw new Error('新画布未返回有效 ID，请重试');
      canvasId = String(draft.id);
    }
    let completed = 0
    for (const node of process.nodes.filter(node => node.kind !== 'text')) {
      checkUser()
      const source = sources.get(node.id)!
      progress(`正在复制文件 ${++completed} / ${sources.size}`)
      if (uploaded.has(source.mediaUrl!)) continue
      const blob = await deps.fetchFile(source.mediaUrl!)
      checkUser()
      if (!blob.size) throw new Error('参考文件为空，请重试')
      const extension = source.mediaUrl!.split('.').pop()!
      const mime = { png:'image/png',jpg:'image/jpeg',webp:'image/webp',gif:'image/gif',avif:'image/avif',mp4:'video/mp4',webm:'video/webm' }[extension]!
      const file = new File([blob], `${source.id}.${extension}`, {type:mime})
      const media = await deps.uploadMedia(file, {canvasId, nodeId:ids.get(node.id)!, nodeType:node.kind === 'audio' ? 'music' : node.kind, uploadRecoveryId:`${canvasId}-${node.id}`})
      checkUser()
      if (!media.url || !media.file_id) throw new Error('参考文件未保存成功，请重试')
      uploaded.set(source.mediaUrl!,media)
    }
    const nodes: CanvasNode[] = layoutCaseNodes(process).map(node => {
      const media = sources.has(node.id) ? uploaded.get(sources.get(node.id)!.mediaUrl!) : undefined
      const config = Object.fromEntries(Object.entries(node.parameters).filter(([key]) => configKeys[key]).map(([key,value]) => [configKeys[key]!, ['duration','seed','max_images'].includes(configKeys[key]!) && Number.isFinite(Number(value)) ? Number(value) : value]))
      const port = outputPort(node.kind)
      return {
        id:ids.get(node.id)!, type:node.kind === 'audio' ? 'music' : node.kind,
        name:node.name, x:80 + node.x * 1.8, y:80 + node.y * 1.8,
        inputPorts:['prompt','reference_images','video_url','audio_url'], outputPorts:[port],
        inputs:{prompt:node.prompt}, config,
        outputs:media ? {[port]:media.url} : node.kind === 'text' ? {output:node.prompt} : {},
        outputUrl:media?.url, outputText:node.kind === 'text' ? node.prompt : undefined,
        status:media || node.kind === 'text' ? 'succeeded' : 'idle',
        data:{promptDraft:node.prompt, ...(media ? {src:media.url,fileId:media.file_id,fileName:media.filename,ossKey:media.key,mime:media.content_type,uploadPending:false} : {})}
      }
    })
    const edges = process.edges.map((edge,index) => {
      const source = process.nodes.find(node => node.id === edge.source)!
      return {id:`edge-${canvasId}-${index}`,source:ids.get(edge.source)!,target:ids.get(edge.target)!,sourceOutput:outputPort(source.kind),targetInput:inputPort(source.kind)}
    })
    checkUser()
    progress('正在创建新画布…')
    const saved = await deps.saveCanvas({id:canvasId,title:`${title} · 同款创作`,nodes,edges,selected_node_id:ids.get(process.nodes.find(node => node.isResult)!.id),zoom:.7,viewport:{x:40,y:40,zoom:.7}})
    checkUser()
    if (String(saved.id || '') !== canvasId) throw new Error('新画布尚未确认保存，请重试')
    savedId = canvasId
    return savedId
  }
  return { copy(progress: (message: string) => void = () => {}) {
    if (!pending) pending = run(progress).finally(() => { pending = undefined })
    return pending
  } }
}
