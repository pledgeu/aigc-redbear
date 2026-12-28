/** Durable image-task submission; uncertain delivery resumes the original request. */
import { toRaw } from 'vue'
import { createId } from '../../lib/identity'
import { canvasApi } from '../../api/canvas-api'
import type { CanvasNode } from '../../../../entities/canvas/model/types'
import type { ImageTaskOptions as Options, ImageToolRequest } from './types'
import { replaceSubmissionLifecycle } from '../submission-intent'
import { isTransientTaskReadError } from '../../../generation-task/model/task-read-error'
import { beginImageToolSubmission, endImageToolSubmission } from './submission-state'
export const createImageTaskController = ({
  nodes, selectedNodeId, activeNodePrompt, isSessionActive, renderPromptEditor,
  buildSaveWorkflowPayload, withSubmission, saveCanvasState, scheduleRemoteSave, submitImageTool,
  resumePendingCanvasTasks, waitForCanvasRunNodeTask, applyGeneratedResultToNode, uploadMediaFile
}: Options) => {
  const imageToolUpload = (blob: Blob, name: string) => {
    const type = ['image/jpeg', 'image/png', 'image/webp'].includes(blob.type) ? blob.type : 'image/png'
    return new File([blob], name, { type })
  }

  const setImageFeaturePrompt = (node: CanvasNode, prompt: string) => {
    node.inputs.prompt = prompt
    node.data = { ...(node.data || {}), promptDraft: prompt, generationPrompt: prompt }
    if (selectedNodeId.value === node.id) {
      activeNodePrompt.value = prompt
      renderPromptEditor()
    }
  }

  const imageToolPending = () => Object.assign(new Error('图片任务已提交，将继续在后台处理'), { imageToolPending: true })
  // Autosave can rebuild the array with Vue proxies while a feature caller
  // still holds the inserted raw object. Compare object identity through the
  // proxy, not array.includes(raw), and keep the live reactive node thereafter.
  const liveNode = (node: CanvasNode) => nodes.value.find(item => toRaw(item) === toRaw(node))
  const runSpecializedImageTool = async (options: ImageToolRequest) => {
    const node = liveNode(options.derived)
    if (!isSessionActive() || !node) throw imageToolPending()
    await canvasApi.checkPrompt([
      node.data?.promptDraft, node.inputs.prompt, options.prompt
    ].filter(Boolean).join('\n'))
    if (!isSessionActive() || !nodes.value.includes(node)) throw imageToolPending()
    if (options.lockSource) {
      const source = await uploadMediaFile(imageToolUpload(options.lockSource, 'lock-source.png'))
      if (options.lockMask) {
        const mask = await uploadMediaFile(imageToolUpload(options.lockMask, 'lock-mask.png'))
        node.data = { ...node.data, inpaint: { ...node.data?.inpaint, sourceUrl: source.url, maskUrl: mask.url, lockOutsideMask: true } }
      } else if (options.outpaintCanvas) {
        node.data = { ...node.data, outpaintCanvas: { ...options.outpaintCanvas, sourceUrl: source.url, lockOriginalPixels: true } }
      }
    }
    const key = createId('image-tool')
    setImageFeaturePrompt(node, String(node.data?.promptDraft || node.inputs.prompt || options.prompt || ''))
    const beforeSubmissionNode: CanvasNode = JSON.parse(JSON.stringify(node))
    // Derived placeholders show a spinner while the image/mask is prepared;
    // that presentation state is not an accepted task to persist in preflight.
    if (!beforeSubmissionNode.data?.generationRequestKey && !beforeSubmissionNode.taskId
      && !beforeSubmissionNode.outputs?.task_id && !beforeSubmissionNode.outputs?.generation_task_id) {
      beforeSubmissionNode.status = 'idle'
    }
    replaceSubmissionLifecycle(node)
    node.data = { ...(node.data || {}), generationRequestKey: key, processingKind: 'ai', serverProcessed: false,
      specializedImageTool: options.tool, generationStage: 'submitting', generationSubmissionStartedAt: Date.now(),
      generationPrompt: String(node.data?.promptDraft || node.inputs.prompt || options.prompt || '') }
    node.status = 'running'
    const form = new FormData()
    form.append('tool', options.tool)
    form.append('image', imageToolUpload(options.imageBlob, 'source-image.png'))
    for (const [name, blob] of [
      ['mask_image', options.maskBlob], ['lock_source', options.lockSource], ['lock_mask', options.lockMask]
    ] as const) if (blob) form.append(name, imageToolUpload(blob, `${name}.png`))
    if (options.prompt) form.append('prompt', options.prompt)
    if (options.size) form.append('size', options.size)
    if (options.numLayers) form.append('num_layers', String(options.numLayers))
    if (options.outpaintCanvas) form.append('outpaint_canvas', JSON.stringify(options.outpaintCanvas))
    // Persist the literal feature prompt, without executing generic skill/model expansion.
    saveCanvasState()
    let dispatched = false
    let submitted: Awaited<ReturnType<typeof submitImageTool>>
    beginImageToolSubmission(key)
    try {
      submitted = await withSubmission(async () => {
        if (!isSessionActive() || !nodes.value.includes(node) || node.data?.generationRequestKey !== key) throw imageToolPending()
        // Capture after the previous autosave has acknowledged this derived node.
        form.set('workflow', JSON.stringify({ ...buildSaveWorkflowPayload(), node_id: node.id }))
        dispatched = true
        return submitImageTool(form, key)
      }, node.id, beforeSubmissionNode)
    } catch (error: any) {
      if (error?.canvasConflictReconciled) throw imageToolPending()
      // The active autosave can fail before the submission coordinator runs.
      // No image-tool POST was sent, so do not describe this as an accepted task.
      if (!dispatched && !error?.imageToolPending) {
        error.canvasSubmissionNotDispatched = true
        if (error?.status === 408) error.message = '画布同步超时，图片处理尚未提交；请稍后重试'
      }
      // A lost submission response does not prove rejection. The server links
      // accepted tasks to this node before returning; workflow recovery finds it.
      if (dispatched && !error?.imageToolPending && (!error?.status || error.status >= 500 || error.status === 408)) {
        node.data = { ...(node.data || {}), generationStage: 'submission_unknown' }
        saveCanvasState()
        void resumePendingCanvasTasks()
        throw imageToolPending()
      }
      throw error
    } finally {
      endImageToolSubmission(key)
    }
    const current = () => isSessionActive() && nodes.value.includes(node)
      && node.data?.generationRequestKey === key
    if (!current()) throw imageToolPending()
    node.taskId = submitted.task_id
    node.outputs = { ...(node.outputs || {}), task_id: submitted.task_id }
    saveCanvasState()
    scheduleRemoteSave()
    try {
      const result = await waitForCanvasRunNodeTask(submitted.task_id)
      if (!current()) throw imageToolPending()
      if (result.status === 'failed') throw Object.assign(
        new Error(result.error || '图片处理失败'), { taskFailureTerminal: true }
      )
      await applyGeneratedResultToNode(node, result)
      saveCanvasState()
      scheduleRemoteSave()
      const meta = result.outputs?.image_tool_metadata || {}
      return {
        model: String(meta.model || node.config.model || ''),
        targetResolution: String(meta.target_resolution || ''),
        originalWidth: Number(meta.original_width || 0), originalHeight: Number(meta.original_height || 0),
        sourceFidelityRefined: !!meta.source_fidelity_refined, elapsedMs: Number(meta.elapsed_ms || 0),
        taskResult: result
      }
    } catch (error: any) {
      if (!current()) throw imageToolPending()
      if (!error?.taskFailureTerminal && (isTransientTaskReadError(error) || /任务等待超时/.test(String(error?.message || '')))) {
        node.data = { ...(node.data || {}), generationStage: 'status_unavailable' }
        saveCanvasState()
        void resumePendingCanvasTasks()
        throw imageToolPending()
      }
      throw error
    }
  }

  const applySpecializedImageResult = async (
    derived: CanvasNode,
    _source: CanvasNode,
    result: { model: string; elapsedMs: number; taskResult: unknown },
    _suffix: string,
    processingLabel: string,
    extraData: Record<string, any> = {}
  ) => {
    const current = liveNode(derived)
    if (!isSessionActive() || !current) throw imageToolPending()
    derived = current
    derived.data = {
      ...(derived.data || {}), generationStage: 'completed', processingLabel,
      processingKind: 'ai', specializedModel: result.model,
      providerElapsedMs: result.elapsedMs || undefined, ...extraData
    }
    saveCanvasState()
    scheduleRemoteSave()
  }

  return { setImageFeaturePrompt, runSpecializedImageTool, applySpecializedImageResult }
}
