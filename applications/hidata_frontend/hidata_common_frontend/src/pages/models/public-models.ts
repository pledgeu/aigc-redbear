import { crbDisplayText } from '@hidata/frontend-sdk/model-display'

export type PublicModel = { code: string; name: string; model_type: string }

export async function fetchPublicModels(): Promise<PublicModel[]> {
  const response = await fetch('/api/ai/public-models', {
    credentials: 'omit',
    signal: AbortSignal.timeout(15000),
  })
  if (!response.ok) throw new Error('模型目录暂时无法加载')
  const { items } = await response.json()
  if (!Array.isArray(items) || items.some(item => !item || typeof item.code !== 'string'
    || typeof item.name !== 'string' || typeof item.model_type !== 'string')) {
    throw new Error('模型目录数据不完整')
  }
  return items
}

const normalize = (value: string) => value.normalize('NFKC').toLowerCase().replace(/[\s_.·-]+/g, '')

export function searchModels(models: PublicModel[], query: string) {
  const term = normalize(query)
  if (!term) return models
  return models.filter(model => [model.name, model.code].some(value =>
    normalize(value).includes(term) || normalize(crbDisplayText(value)).includes(term)))
}
