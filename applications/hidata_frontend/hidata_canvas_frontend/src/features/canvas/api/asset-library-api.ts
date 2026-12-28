import { authFetch } from '../../../shared/api/auth'

export type LibraryAsset = {
  id: number
  kind: 'image' | 'video' | 'audio'
  name: string
  url: string
  thumbnail_url: string
  source: 'upload' | 'generated'
  folder_id: string
  favorite: boolean
  size?: number
  duration?: number
  width?: number
  height?: number
  created_at?: string
}
export type AssetFolder = { id: string; name: string }
export type AssetAction = 'rename' | 'move' | 'favorite' | 'unfavorite' | 'archive' | 'restore'
async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await authFetch(`/api/assets/${path}`, init)
  const payload = await response.json().catch(() => ({}))
  if (!response.ok || (payload.code !== undefined && payload.code !== 200)) throw new Error(payload.message || (typeof payload.detail === 'string' ? payload.detail : '资产操作失败，请重试'))
  return payload.data ?? payload
}
export const assetLibraryApi = {
  list: (query: URLSearchParams, signal: AbortSignal) => request<{ records: LibraryAsset[]; total: number }>(`library?${query}`, { signal }),
  folders: () => request<{ folders: AssetFolder[] }>('folders'),
  createFolder: (name: string) => request<AssetFolder>('folders', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) }),
  update: (ids: number[], action: AssetAction, extra: { name?: string; folder_id?: string } = {}) => request<{ updated: number }>('batch', {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ file_ids: ids, action, ...extra })
  })
}
