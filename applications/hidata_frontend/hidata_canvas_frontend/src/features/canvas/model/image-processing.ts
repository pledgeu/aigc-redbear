import type { CanvasNode } from '../../../entities/canvas/model/types'

export const getImageProcessingInfo = (node: CanvasNode) => {
  const data = node.data || {}
  const reportedModel = String(data.specializedModel || '')
  const publicModelName = (value: string) => value
    .replace(/^WaveSpeed(?: AI)?\s+/i, '')
    .trim()
  // Old dedicated-tool results predate processingKind. A generic inherited
  // config.model on a local crop/upscale is not evidence of an AI call.
  const legacyAi = ['image-upscale-ai', 'quick-image-edit', 'remove-background', 'outpaint']
    .includes(String(data.imageFeatureType || ''))
    && String(node.config?.model || '').startsWith('WaveSpeed ')
  const processingKind = reportedModel || data.processingKind === 'ai' || legacyAi
    ? 'ai'
    : data.processingKind === 'local'
      || ['editor', 'upscale'].includes(String(data.imageFeatureType || ''))
      || data.gridCutSourceId
      ? 'local'
      : ''
  return {
    processingKind,
    specializedModel: processingKind === 'ai'
      ? publicModelName(
          reportedModel || String(node.config?.model || '')
        )
      : ''
  }
}

export const describeImageProcessing = (info: {
  processingKind: string
  specializedModel: string
}) => {
  if (info.processingKind === 'ai') {
    return info.specializedModel
      ? `该图片由专用 AI 图像处理模型 ${info.specializedModel} 处理`
      : '该图片由专用 AI 图像处理服务处理'
  }
  if (info.processingKind === 'local') {
    return '该图片由本地确定性工具处理，未调用 AI 生成模型'
  }
  return '该图片为处理结果，处理来源以原始记录为准'
}
