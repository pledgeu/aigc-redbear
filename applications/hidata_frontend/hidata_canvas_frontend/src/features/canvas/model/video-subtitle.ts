import type { CanvasNode } from '../../../entities/canvas/model/types'

export const SUBTITLE_MODEL = 'video-subtitle-erase'
export const SUBTITLE_PROMPT = 'Remove only the overlaid subtitles. Reconstruct the background consistently across frames and preserve all other content and the original timeline.'
export const isSubtitleRemovalNode = (node: CanvasNode) => node.type === 'video' && node.config.model === SUBTITLE_MODEL

export const subtitleRemovalOverrides = (source: CanvasNode, sourceUrl: string, id: string) => ({
  id,
  name: `${source.name || 'Video'} · 去字幕`,
  status: 'idle' as const,
  inputs: { prompt: SUBTITLE_PROMPT, video_url: sourceUrl, video_urls: [sourceUrl] },
  config: { model: SUBTITLE_MODEL, generation_mode: 'video_edit' },
  outputUrl: '',
  outputs: {},
  data: {
    taskMode: 'video_edit',
    videoFeatureType: 'subtitle-removal',
    videoFeatureSourceId: source.id,
    subtitleSourceDuration: Number(source.data?.mediaDuration || 0),
    processingLabel: '自动识别字幕并去除',
    promptDraft: SUBTITLE_PROMPT
  }
})

export const activeSubtitleResult = (nodes: CanvasNode[], sourceId: string) => nodes.find((node) => (
  isSubtitleRemovalNode(node)
  && node.data?.videoFeatureSourceId === sourceId
  && node.status === 'running'
))
