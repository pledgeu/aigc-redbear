import type {
  CanvasNode
} from '../../../entities/canvas/model/types'

export type CanvasResultImageOutput = {
  url: string
  output: Record<string, any>
}

const asRecord = (value: any): Record<string, any> | null => (
  value && typeof value === 'object' && !Array.isArray(value)
    ? value
    : null
)

const firstUrl = (...values: any[]) => {
  for (const value of values) {
    const url = typeof value === 'string' ? value.trim() : ''
    if (url) return url
  }
  return ''
}

/**
 * Normalize every image returned by compatibility and native generation APIs.
 * A single provider task may persist multiple ordered output rows, while the
 * legacy top-level image_url only points at the first one.
 */
export const getCanvasResultImageOutputs = (
  result: any
): CanvasResultImageOutput[] => {
  const resolved: CanvasResultImageOutput[] = []
  const seen = new Set<string>()

  const append = (value: any) => {
    if (typeof value === 'string') {
      const url = value.trim()
      if (!url || seen.has(url)) return
      seen.add(url)
      resolved.push({ url, output: { image_url: url } })
      return
    }
    const output = asRecord(value)
    if (!output) return
    const outputType = String(
      output.output_type || output.type || output.media_type || ''
    ).trim().toLowerCase()
    if (
      outputType
      && !outputType.includes('image')
      && /video|audio|text/.test(outputType)
    ) return
    const file = asRecord(output.file)
    const data = asRecord(output.data)
    const url = firstUrl(
      output.public_url,
      output.image_url,
      output.output_url,
      output.url,
      output.cdn,
      file?.public_url,
      file?.url,
      data?.public_url,
      data?.image_url,
      data?.url
    )
    if (!url || seen.has(url)) return
    seen.add(url)
    resolved.push({
      url,
      output: { ...output, image_url: output.image_url || url }
    })
  }

  const appendCollection = (value: any) => {
    if (Array.isArray(value)) value.forEach(append)
  }

  appendCollection(result?.outputs)
  appendCollection(result?.images)
  appendCollection(result?.image_urls)

  const outputContainer = asRecord(result?.outputs)
  if (outputContainer) {
    appendCollection(outputContainer.images)
    appendCollection(outputContainer.image_urls)
    appendCollection(outputContainer.items)
    append(outputContainer)
  }

  // Compatibility endpoints keep these aliases for old clients. Append them
  // last so persisted output sort_order remains the version order.
  append({
    image_url: result?.image_url,
    output_url: result?.output_url,
    cdn: result?.cdn
  })
  const stickerFiles = resolved.filter(({ output }) => ['animation', 'cover'].includes(output.metadata?.sticker_role))
    .map(({ url, output }) => ({ public_url: url, metadata: { sticker_role: output.metadata.sticker_role, output_format: output.metadata.output_format } }))
  if (stickerFiles.length === 2) {
    for (const item of resolved) item.output.sticker_files = stickerFiles
  }
  return resolved
}

export const getCanvasResultOutputUrl = (result: any) =>
  result?.output_url
  || result?.image_url
  || result?.video_url
  || result?.audio_url
  || result?.cdn
  || result?.outputs?.image_url
  || result?.outputs?.video_url
  || result?.outputs?.audio_url
  || result?.outputs?.cdn
  || ''

export const getCanvasResultOutputText = (
  result: any,
  fallback = ''
) =>
  result?.output_text
  || result?.outputs?.prompt_desc
  || result?.outputs?.output
  || fallback

export const getMissingCanvasMediaMessage = (
  node: CanvasNode,
  result: any
) => {
  if (result?.status === 'failed') return ''
  if (node.type !== 'image' && node.type !== 'video') {
    return ''
  }
  if (
    node.type === 'image'
    && getCanvasResultImageOutputs(result).length > 0
  ) return ''
  if (getCanvasResultOutputUrl(result)) return ''
  const mediaName = node.type === 'video' ? '视频' : '图片'
  return result?.error
    || result?.outputs?.error
    || `${mediaName}生成完成但没有返回可显示地址，请检查 AI 服务和 OSS 上传日志`
}
