import { isMaterialMedia, materialMediaUrl } from './materialMedia.ts'
import type { HomeMaterial } from './materialCatalog'

let pending: Promise<HomeMaterial[]> | undefined

function isMaterial(value: unknown): value is HomeMaterial {
  if (!value || typeof value !== 'object') return false
  const item = value as Record<string, unknown>
  return typeof item.id === 'string' && /^(pre|team)-\d+$/.test(item.id)
    && ['title', 'category', 'description', 'prompt'].every(key => typeof item[key] === 'string')
    && ['canvas', 'video'].includes(String(item.collection))
    && ['image', 'video'].includes(String(item.mediaType))
    && Array.isArray(item.tags) && item.tags.every(tag => typeof tag === 'string')
    && isMaterialMedia(item.image, 'previews') && isMaterialMedia(item.mediaUrl, 'originals')
}

export function loadImportedMaterials(): Promise<HomeMaterial[]> {
  if (!pending) {
    pending = (async () => {
      const catalogs = await Promise.all(['team', 'pre'].map(async source => {
        const response = await fetch(`${import.meta.env.BASE_URL}materials/${source}/catalog.json`, { signal: AbortSignal.timeout(20000) })
        if (!response.ok) throw new Error('素材目录加载失败')
        const data: unknown = await response.json()
        if (!data || typeof data !== 'object' || !('items' in data) || !Array.isArray(data.items)
          || !data.items.every(isMaterial) || new Set(data.items.map(item => item.id)).size !== data.items.length) {
          throw new Error('素材目录格式无效')
        }
        return data.items.map(item => ({ ...item, image: materialMediaUrl(item.image), mediaUrl: materialMediaUrl(item.mediaUrl!) }))
      }))
      return catalogs.flat()
    })().catch(error => { pending = undefined; throw error })
  }
  return pending
}
