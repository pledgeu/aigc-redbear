import type { CanvasNode } from '../../../entities/canvas/model/types'

/** Accept native output rows and the legacy Canvas audio collection. */
export const getAudioTracks = (node: CanvasNode): Record<string, any>[] => {
  const outputs = node.outputs as any
  const rows = Array.isArray(outputs) ? outputs : Array.isArray(outputs?.audios) ? outputs.audios : []
  const tracks: Record<string, any>[] = []
  const seen = new Set<string>()
  for (const row of rows) {
    if (!row || (row.output_type && row.output_type !== 'audio')) continue
    const url = row.public_url || row.audio_url || row.url
    if (typeof url !== 'string' || !url.trim() || seen.has(url)) continue
    seen.add(url)
    tracks.push({ ...row, url })
  }
  if (!tracks.length) {
    const url = node.outputUrl || outputs?.audio_url || node.data?.src
    if (url) tracks.push({ ...outputs, url })
  }
  return tracks
}

export const applyAudioTrack = (node: CanvasNode, url: string): boolean => {
  const tracks = getAudioTracks(node)
  const track = tracks.find((item) => item.url === url)
  if (!track) return false
  node.outputs = { ...(Array.isArray(node.outputs) ? {} : node.outputs), audios: tracks, audio_url: url }
  node.outputUrl = url
  node.data = { ...(node.data || {}), src: url,
    fileName: track.file_name || track.title || '', fileSize: Number(track.file_size) || 0 }
  return true
}
