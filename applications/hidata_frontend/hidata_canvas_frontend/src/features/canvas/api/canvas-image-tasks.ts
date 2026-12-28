import { getCachedUser } from '../../../shared/api/auth'
type Ports = {
  request: <T>(path: string, init?: RequestInit) => Promise<T>
  upload: (file: File) => Promise<{ file_id: number }>
  save: (document: any) => Promise<{ id?: string | number; revision?: number }>
}
const models: Record<string, string> = {
  upscale: 'ws-image-upscale', 'edit-qwen': 'ws-image-edit-qwen', erase: 'ws-image-erase',
  outpaint: 'ws-image-outpaint', 'remove-background': 'ws-image-remove-background', layered: 'ws-image-layered'
}
/** Preserve the exact priced body across uncertain delivery and reloads. */
export async function submitCanvasImageTool(form: FormData, key: string, ports: Ports) {
  const userId = getCachedUser()?.id
  if (!userId) throw new Error('请登录后提交图片处理任务')
  const storageKey = `hidata.canvas.image-task.${userId}.${key}`
  let saved: { body: Record<string, any>; workflow_id: string; node_id: string } | undefined
  const snapshot = localStorage.getItem(storageKey)
  if (snapshot) saved = JSON.parse(snapshot)
  if (!saved) {
    const tool = String(form.get('tool') || '')
    if (!models[tool]) throw new Error('不支持的图片处理工具')
    const workflow = JSON.parse(String(form.get('workflow') || '{}'))
    if (!workflow.node_id) throw new Error('图片处理缺少画布节点')
    const document = await ports.save(workflow)
    if (!document.id) throw new Error('请先保存画布后重试图片处理')
    const files: Array<{ file_id: number; role: string }> = []
    const provider_options: Record<string, unknown> = {}
    for (const field of ['image', 'mask_image']) {
      const value = form.get(field)
      if (!(value instanceof File) || !value.size) {
        if (field === 'image' || (field === 'mask_image' && tool === 'erase')) throw new Error('图片处理缺少原图或蒙版')
        continue
      }
      const file = await ports.upload(value)
      if (!Number.isSafeInteger(file.file_id) || file.file_id <= 0) throw new Error('上传未返回有效文件标识')
      files.push({ file_id: file.file_id, role: 'reference_image' })
    }
    if (form.get('num_layers')) provider_options.num_layers = Number(form.get('num_layers'))
    saved = {
      workflow_id: String(document.id), node_id: String(workflow.node_id),
      body: {
        model_code: models[tool], task_type: 'image_to_image', title: `图片工具 ${tool}`,
        prompt: String(form.get('prompt') || '执行指定图片工具；不要修改未指定区域'), input_files: files,
        params: { provider_options, canvas_context: { canvas_id: Number(document.id), node_id: workflow.node_id, revision: document.revision } }
      }
    }
    localStorage.setItem(storageKey, JSON.stringify(saved))
  }
  const body = JSON.stringify(saved.body)
  const quote = await ports.request<{ quote_token: string; quoted_point: number }>('/api/generation/quote', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body
  })
  if (!quote.quote_token || !Number.isFinite(quote.quoted_point)) throw new Error('图片任务报价无效，未提交任务')
  const accepted = await ports.request<{ task_id: string }>('/api/generation/tasks', {
    method: 'POST', headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key, 'X-Generation-Quote-Token': quote.quote_token }, body
  })
  if (!accepted.task_id) throw new Error('提交结果待核对，请勿创建重复任务')
  return { task_id: accepted.task_id, workflow_id: saved.workflow_id, node_id: saved.node_id }
}
