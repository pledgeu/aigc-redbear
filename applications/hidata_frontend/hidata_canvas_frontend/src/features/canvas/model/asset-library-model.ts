export type AssetLibraryView = 'grid' | 'list'
export type AssetLibrarySource = 'all' | 'upload' | 'generated'
export type AssetLibrarySort = 'newest' | 'oldest' | 'name'

export type AssetLibraryItem = {
  id: number
  kind: 'image' | 'video' | 'audio'
  name: string
  url: string
  thumbnailUrl: string
  source: 'upload' | 'generated'
  created_at?: string
  duration?: number
  width?: number
  height?: number
  aspectRatio?: number
  previewUnavailable?: boolean
}

export const normalizeAssetLibraryItem = (record: any): AssetLibraryItem | null => {
  const directUrl = String(record?.url || '').trim()
  const thumbnailUrl = String(record?.thumbnail_url || record?.thumbnailUrl || '').trim()
  let kind = String(record?.kind || '').toLowerCase()
  if (!['image', 'video', 'audio'].includes(kind)) {
    const value = `${record?.name || ''} ${directUrl} ${thumbnailUrl}`.toLowerCase().split('?', 1)[0]
    kind = /\.(mp4|mov|webm|m4v|avi)$/.test(value)
      ? 'video'
      : /\.(mp3|wav|m4a|aac|ogg|flac)$/.test(value)
        ? 'audio'
        : /\.(png|jpe?g|webp|gif|bmp|avif|svg)$/.test(value) ? 'image' : ''
  }
  if (!['image', 'video', 'audio'].includes(kind)) return null
  // Older uploaded images may only have a thumbnail URL. It still points at the
  // owned upload endpoint, so keep those assets usable instead of silently skipping them.
  const url = directUrl || (kind === 'image' ? thumbnailUrl : '')
  if (!url) return null
  const width = Number(record?.width || 0)
  const height = Number(record?.height || 0)
  return {
    id: Number(record.id),
    kind: kind as AssetLibraryItem['kind'],
    name: String(record.name || '未命名素材'),
    url,
    thumbnailUrl: thumbnailUrl || url,
    source: record.source === 'upload' ? 'upload' : 'generated',
    created_at: record.created_at,
    duration: Number(record.duration || 0) || undefined,
    width: width > 0 ? width : undefined,
    height: height > 0 ? height : undefined,
    aspectRatio: width > 0 && height > 0
      ? width / height
      : undefined
  }
}
