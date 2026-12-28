/** Presentation only: never use these names as routing or saved model values. */
const providerNames = /Token\s*6688|AI\s*工坊|WaveSpeed(?:\s*AI)?|Azure(?:\s*OpenAI)?|RayiX|Oasis(?:API)?|FullCup(?:\s*AI)?|锦川|小[橘桔]子(?:\s*API)?|API易|火山引擎方舟|火山引擎|阿里云百炼|百炼|移动云|腾讯云(?:\s*(?:VOD|TokenHub))?|豆包|Doubao|可灵\s*AI\s*开放平台|xAI\s*API/gi

export const historicalCanvasModelCodes: Record<string, string> = {
  'Kling 4.0（AI工坊）': 'token6688-kling-v4',
  'Seedance 2.5 · 特价按秒（AI工坊）': 'token6688-seedance-2-5-promo',
  'Seedance 2.5 · 特价按次（AI工坊）': 'token6688-seedance-2-5-special',
  'Wan 3.0（AI工坊）': 'token6688-wan-3-0',
  'MU Video（AI工坊）': 'token6688-mu-video',
  'Vidu Q4（AI工坊）': 'token6688-viduq4',
  'WaveSpeed Image Upscaler': 'wavespeed-image-upscaler',
  'WaveSpeed Qwen Image Layered': 'wavespeed-qwen-image-layered',
  'WaveSpeed Qwen Image Edit': 'wavespeed-qwen-image-edit',
  'WaveSpeed Background Remover': 'wavespeed-background-remover'
}

const historicalLabels: Record<string, string> = {
  'hispeed-seedance-2-5': 'HiSpeed seedance2.5',
  'token6688-seedance-2-5-promo': 'seedance2-5',
  'token6688-seedance-2-5-special': 'seedance2-5 次',
  'token6688-kling-v4': 'Kling 4-0',
  'token6688-wan-3-0': 'Wan 3-0',
  'token6688-mu-video': 'MU Video',
  'token6688-viduq4': 'Vidu Q4'
}

export function canvasPublicText(value: string): string {
  return value.replace(providerNames, '')
    .replace(/[（(]\s*[）)]/g, '')
    .replace(/\s*[·・|｜]\s*(?=$|[）)])/g, '')
    .replace(/\s{2,}/g, ' ').trim()
}

/** Configured names keep their spelling and separators, including custom aliases. */
export function canvasConfiguredModelLabel(value: string): string {
  // HiSpeed is part of the name. Older catalogs split it or added a separate Hi prefix.
  if (/^(?:Hi\s+)*(?:Hi\s?Speed seedance2\.5|Seedance 2\.5 · HiSpeed)$/.test(value.trim())) {
    return 'HiSpeed seedance2.5'
  }
  const hiSpeed = value.trim().match(/^(?:Hi\s+)*(HiSpeed\b.*)$/)?.[1]
  if (hiSpeed) return hiSpeed
  const name = canvasPublicText(value)
    .replace(/^(?:Hi(?=\s|[A-Z0-9\u4e00-\u9fff])\s*)+/, '')
    .replace(/\s*[·・|｜]?\s*特价按(?:次|秒)/g, '')
    .replace(/\s*[（(](?:文生图|图生图|图片编辑|图片生成\s*\/\s*编辑)[）)]/g, '')
    .replace(/\s*(?:文生图|图生图|图片编辑|图片生成\s*\/\s*编辑)\s*$/, '')
    .trim()
  return name || '模型'
}

export const canvasHistoricalModelLabel = (value: string) => {
  const code = historicalCanvasModelCodes[value] || value
  return historicalLabels[code] ? canvasConfiguredModelLabel(historicalLabels[code]!) : ''
}
