export type ArkVirtualHumanAsset = {
  id: string
  recordId?: number
  assetUri: string
  groupId: string
  name: string
  kind: 'real' | 'virtual'
  status: string
  source: 'volcengine' | 'ecloud' | 'oasis' | 'rayix' | 'manual'
  providerCode?: 'volcengine' | 'ecloud' | 'oasis' | 'rayix'
  createdAt?: string
  updatedAt?: string
  previewUrl?: string
  referenceUrl?: string
  projectName?: string
  removable?: boolean
  authorizationType?: 'delegated'
}

export type ArkPortraitMode =
  | 'none'
  | 'virtual'
  | 'real'

const unavailablePreview = 'data:image/svg+xml,' + encodeURIComponent(
  '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
  + '<rect width="64" height="64" rx="10" fill="#3a4149"/>'
  + '<circle cx="32" cy="24" r="10" fill="#9aa8b5"/>'
  + '<path d="M14 56v-6a18 18 0 0 1 36 0v6" fill="#9aa8b5"/></svg>'
)

export const handlePortraitPreviewError = (event: Event) => {
  const image = event.target
  if (!(image instanceof HTMLImageElement) || image.src === unavailablePreview) return
  image.src = unavailablePreview
  image.alt = '预览暂不可用'
}

export const normalizeArkPortraitAsset = (value: any): ArkVirtualHumanAsset | null => {
  const id = String(value?.asset_id || '').trim()
  const providerCode = (
    value?.provider_code === 'ecloud'
    || value?.provider_code === 'oasis'
    || value?.provider_code === 'rayix'
  ) ? value.provider_code : 'volcengine'
  const validId = providerCode === 'rayix'
    ? /^ast-[A-Za-z0-9-]+$/.test(id)
    : /^asset-[A-Za-z0-9-]+$/.test(id)
  if (!validId) return null
  const kind = (value?.kind === 'virtual' || (!value?.kind && value?.asset_id)) ? 'virtual' : 'real'
  return {
    id,
    recordId: Number.isSafeInteger(value?.id) && value.id > 0 ? value.id : undefined,
    assetUri: String(value?.asset_uri || `asset://${id}`).trim(),
    groupId: String(value?.group_id || '').trim(),
    name: String(value?.display_name || value?.name || value?.group_name || id).trim(),
    kind,
    status: String(value?.status || 'Active').trim(),
    source: (
      value?.source === 'volcengine'
      || value?.source === 'ecloud'
      || value?.source === 'oasis'
      || value?.source === 'rayix'
    ) ? value.source : value.source === 'manual' ? 'manual' : providerCode,
    providerCode,
    createdAt: String(value?.created_at || '').trim(),
    updatedAt: String(value?.updated_at || '').trim(),
    previewUrl: String(value?.source_url || value?.preview_url || value?.reference_url || '').trim() || undefined,
    referenceUrl: String(value?.reference_url || '').trim() || undefined,
    projectName: String(value?.project_name || '').trim() || undefined,
    removable: value?.authorization_type !== 'delegated' && Number.isSafeInteger(value?.id) && value.id > 0,
    authorizationType: value?.authorization_type === 'delegated'
      ? 'delegated'
      : undefined
  }
}
