import { authFetch } from '../../../shared/api/auth'

export const renameMediaFile = async (identity: { url?: string; file_id?: number }, name: string) => {
  const response = await authFetch('/api/assets/media/name', {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...identity, name })
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok || (payload.code !== undefined && payload.code !== 200)) {
    throw new Error(payload.message || (typeof payload.detail === 'string' ? payload.detail : '素材改名失败，请重试'))
  }
  const result = (payload.data ?? payload) as { file_id: number; name: string }
  if (!Number.isSafeInteger(result.file_id) || result.file_id <= 0 || result.name !== name) throw new Error('素材名称未确认保存，请重试')
  return result
}
