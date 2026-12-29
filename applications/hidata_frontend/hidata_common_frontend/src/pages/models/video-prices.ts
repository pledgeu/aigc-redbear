import type { PublicModel } from './public-models'

export const resolutions = ['480p', '720p', '1080p', '4K'] as const
export type PriceUnit = 'second' | 'million_tokens'
type Rate = {
  code: string
  resolution: (typeof resolutions)[number]
  unit: PriceUnit
  text: string | null
  image: string | null
  video: string | null
  input_video: string | null
}
export type VideoPrices = { items: Rate[]; point_value_cny: string | null }
export type VideoPriceGroup = { model: PublicModel; unit: PriceUnit; rates: Rate[] }

function validAmount(value: unknown) {
  return value === null || (typeof value === 'string' && /^(0|[1-9]\d*)(\.\d+)?$/.test(value) && /[1-9]/.test(value))
}

export async function fetchVideoPrices(): Promise<VideoPrices> {
  const response = await fetch('/api/ai/video-prices', { credentials: 'omit', signal: AbortSignal.timeout(15000) })
  if (!response.ok) throw new Error('视频价格暂时无法加载')
  const data = await response.json()
  if (!Array.isArray(data?.items) || !validAmount(data.point_value_cny)) throw new Error('视频价格数据不完整')
  const units = new Map<string, PriceUnit>()
  const seen = new Set<string>()
  for (const row of data.items) {
    if (!row || typeof row.code !== 'string' || !row.code.trim() || !resolutions.includes(row.resolution)
      || !['second', 'million_tokens'].includes(row.unit)
      || (units.has(row.code) && units.get(row.code) !== row.unit)
      || ![row.text, row.image, row.video, row.input_video].every(validAmount)
      || !(row.text || row.image || row.video)
      || seen.has(row.code + '/' + row.resolution)) throw new Error('视频价格数据不完整')
    units.set(row.code, row.unit)
    seen.add(row.code + '/' + row.resolution)
  }
  return data
}

export function groupVideoPrices(models: PublicModel[], rows: Rate[]): VideoPriceGroup[] {
  // The public catalog determines visibility. Variants with similar names may use different billing.
  return models.flatMap(model => {
    if (model.model_type !== 'video') return []
    const rates = rows.filter(row => row.code === model.code)
      .sort((a, b) => resolutions.indexOf(a.resolution) - resolutions.indexOf(b.resolution))
    return rates.length ? [{ model, unit: rates[0].unit, rates }] : []
  })
}
