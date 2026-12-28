/** Resume legacy browser-side pixel locking, keeping generated output on failure. */
import type { Ref } from 'vue'
import type { CanvasNode, CanvasEdge } from '../../../../entities/canvas/model/types'
import { getNodeOutputUrl } from '../media-presentation'
import { loadImageProcessing } from '../../lib/image-processing-loader'
import type { Persistence, ImageIO } from './types'

type Options = Persistence & ImageIO & {
  edges: Ref<CanvasEdge[]>
  propagateDataToNode: (nodeId: string) => void
  flushAutoSave: () => Promise<unknown>
  notify: (message: string) => void
}

export const createImageMaskLockController = ({
  edges, propagateDataToNode, flushAutoSave, notify, saveCanvasState, scheduleRemoteSave,
  fetchImageSourceBlob, uploadMediaFile, getMediaOutputs
}: Options) => {
  const maskLockReconciliations = new Map<string, Promise<void>>()

  const lockInpaintResultOutsideMask = async (
    node: CanvasNode,
    generatedUrl: string
  ) => {
    const inpaint = node.data?.inpaint || node.data?.outpaintCanvas
    const sourceUrl = String(inpaint?.sourceUrl || '')
    const maskUrl = String(inpaint?.maskUrl || '')
    const outpaint = node.data?.outpaintCanvas
    if (!(inpaint?.lockOutsideMask || outpaint?.lockOriginalPixels) || !sourceUrl || (!maskUrl && !outpaint) || !generatedUrl) return
    node.status = 'uploading'
    node.data = {
      ...(node.data || {}),
      processingLabel: '正在锁定选区外原图像素',
      inpaint: {
        ...inpaint,
        generatedOutputUrl: generatedUrl,
        pixelLockAttempts: Number(inpaint?.pixelLockAttempts || 0) + 1,
        pixelLockStatus: 'processing',
        pixelLockError: undefined
      }
    }
    saveCanvasState()
    try {
      const { createMaskLockedImage, createOutpaintLockedImage } = await loadImageProcessing()
      const [sourceBlob, generatedBlob, maskBlob] = await Promise.all([
        fetchImageSourceBlob(sourceUrl),
        fetchImageSourceBlob(generatedUrl),
        maskUrl ? fetchImageSourceBlob(maskUrl) : Promise.resolve(null)
      ])
      const compositeBlob = outpaint?.lockOriginalPixels
        ? await createOutpaintLockedImage(sourceBlob, generatedBlob, outpaint.width, outpaint.height, outpaint.placement)
        : await createMaskLockedImage(sourceBlob, generatedBlob, maskBlob!)
      const file = new File([compositeBlob], `precision-replace-${Date.now()}.png`, { type: 'image/png' })
      const stored = await uploadMediaFile(file, node)
      node.outputUrl = stored.url
      node.outputs = {
        ...(node.outputs || {}),
        ...getMediaOutputs('image', stored.url),
        file_id: stored.file_id
      }
      node.status = 'succeeded'
      node.error = undefined
      node.data = {
        ...(node.data || {}),
        src: stored.url,
        fileName: stored.filename || file.name,
        mime: stored.content_type || file.type,
        fileSize: stored.size || file.size,
        fileId: stored.file_id,
        ossKey: stored.key,
        uploadPending: false,
        processingLabel: '精准替换 · 选区外已锁定',
        inpaint: {
          ...(node.data?.inpaint || {}),
          pixelLockStatus: 'completed',
          compositeUrl: stored.url
        }
      }
      edges.value
        .filter((edge) => edge.source === node.id)
        .forEach((edge) => propagateDataToNode(edge.target))
      saveCanvasState()
      await flushAutoSave().catch(() => undefined)
    } catch (error: any) {
      node.status = 'succeeded'
      node.outputUrl = generatedUrl
      node.data = {
        ...(node.data || {}),
        src: generatedUrl,
        processingLabel: '精准替换',
        inpaint: {
          ...(node.data?.inpaint || {}),
          pixelLockStatus: 'failed',
          pixelLockError: error?.message || '选区外像素锁定失败'
        }
      }
      edges.value
        .filter((edge) => edge.source === node.id)
        .forEach((edge) => propagateDataToNode(edge.target))
      saveCanvasState()
      scheduleRemoteSave()
      notify('精准替换已生成，但选区外像素锁定失败，已保留模型结果')
    }
  }

  const reconcileMaskLockedResult = (
    node: CanvasNode,
    generatedUrlOverride = ''
  ) => {
    const inpaint = node.data?.inpaint || node.data?.outpaintCanvas
    const pixelLockStatus = String(inpaint?.pixelLockStatus || '')
    const pixelLockAttempts = Number(inpaint?.pixelLockAttempts || 0)
    const generatedUrl = String(
      generatedUrlOverride || getNodeOutputUrl(node) || ''
    )
    if (
      !(inpaint?.lockOutsideMask || node.data?.outpaintCanvas?.lockOriginalPixels)
      || !generatedUrl
      || pixelLockStatus === 'completed'
      || pixelLockAttempts >= 5
    ) return
    const existing = maskLockReconciliations.get(node.id)
    if (existing) return existing
    const operation = lockInpaintResultOutsideMask(
      node,
      generatedUrl
    ).finally(() => {
      if (maskLockReconciliations.get(node.id) === operation) {
        maskLockReconciliations.delete(node.id)
      }
    })
    maskLockReconciliations.set(node.id, operation)
    return operation
  }

  return { reconcileMaskLockedResult }
}
