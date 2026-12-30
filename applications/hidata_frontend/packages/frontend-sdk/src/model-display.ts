/** User-facing names only. Keep API codes, saved model values and routing unchanged. */
const crbSite = 'www.aicrb.com'

/** Format model labels and service messages, never request fields or links. */
export function crbDisplayText(value?: string | null): string {
  return (value ?? '')
    .replace(/\bredbearhub-(?=[a-z0-9])/gi, `${crbSite} · `)
    .replace(/\bredbearhub_api_key\b/gi, `${crbSite} API Key`)
    .replace(/\b(?:redbear\s*hub|hub\.redbearai\.com)\b/gi, crbSite)
}

/** Allow pasting a displayed model code into a search over the original codes. */
export function crbSearchTerm(value: string): string {
  return value.trim()
    .replace(/^www\.aicrb\.com\s*·\s*/i, 'redbearhub-')
    .replace(/^www\.aicrb\.com$/i, 'redbearhub')
}

const modelLabels: Record<string, string> = {
  "redbearhub-seedance-2-5": `${crbSite} · seedance2.5`,
  "hispeed-seedance-2-5": `${crbSite} · seedance2.5`,
  "nano-banana-3-text-to-image": "Nano Banana 3",
  "nano-banana-3-image-edit": "Nano Banana 3",
  "nano banana 3": "Nano Banana 3",
  "nano banana 3 edit": "Nano Banana 3",
  "midjourney-text-to-image": "Midjourney",
  "midjourney-image-edit": "Midjourney",
  "midjourney": "Midjourney",
  "midjourney 风格参考": "Midjourney",
  "nano-banana-2-1-text-to-image": "Nano Banana 2.1",
  "nano-banana-2-1-image-edit": "Nano Banana 2.1",
  "nano banana 2.1": "Nano Banana 2.1",
  "nano banana 2.1 edit": "Nano Banana 2.1",
  "muse-image-text-to-image": "Muse Image",
  "muse-image-image-edit": "Muse Image",
  "muse image": "Muse Image",
  "muse image edit": "Muse Image",
  "doubao-seedance-2-0": "Seedance2.0",
  "rayix-seedance-2-0": "Seedance2.0",
  "oasis-seedance-2-0": "Seedance2.0",
  "moma-seedance-2-0": "Seedance2.0",
  "doubao-seedance-2-0-fast": "Seedance2.0 fast",
  "doubao-seedance-2-0-mini": "Seedance2.0 mini",
  "doubao-seedance-2-5": "Seedance2.5",
  "jinchuan-seedance-2-5": "SD2.5",
  "minimax-h3": "MiniMax H3",
  "osprey-minimax-h3": "MiniMax H3",
  "rayix-minimax-h3": "MiniMax H3",
  "tencent-minimax-h3": "MiniMax H3",
  "tencent-minimax-h3-max": "MiniMax H3 Max",
  "hy-video-1-5": "Hy-Video-v1.5",
  "nano-banana-pro-image-edit": "Nano Banana pro",
  "nano-banana-pro-text-to-image": "Nano Banana pro",
  "nano-banana-2-image-edit": "Nano Banana 2",
  "nano-banana-2-text-to-image": "Nano Banana 2",
  "nano-banana-image-edit": "Nano Banana",
  "nano-banana-text-to-image": "Nano Banana",
  "gpt-image-2-6-text-to-image": "Image2.6",
  "gpt-image-2-6-image-edit": "Image2.6",
  "gpt-image-2-5-image-edit": "Image2.5",
  "gpt-image-2-5-text-to-image": "Image2.5",
  "gpt-image-2-image-edit": "Image2",
  "gpt-image-2-text-to-image": "Image2",
  "azure-gpt-image-2-text-to-image": "Image2",
  "azure-gpt-image-2-image-edit": "Image2",
  "azure-gpt-image-2-5-text-to-image": "Image2.5",
  "azure-gpt-image-2-5-image-edit": "Image2.5",
  "image2": "Image2",
  "image2 edit": "Image2",
  "image2.5": "Image2.5",
  "image2.5 edit": "Image2.5",
  "gpt image 2": "Image2",
  "gpt image 2 edit": "Image2",
  "gpt image 2.5": "Image2.5",
  "gpt image 2.5 edit": "Image2.5",
  "nano banana": "Nano Banana",
  "nano banana edit": "Nano Banana",
  "nano banana 2": "Nano Banana 2",
  "nano banana 2 edit": "Nano Banana 2",
  "nano banana pro": "Nano Banana pro",
  "nano banana pro edit": "Nano Banana pro"
}

const providerPrefix = /^(?:(?:WaveSpeed(?: AI)?|Azure(?: OpenAI)?|RayiX|Oasis|Doubao|火山引擎方舟|火山引擎|阿里云百炼|百炼|移动云|豆包|可灵 AI 开放平台|xAI API)[\s_-]*)+/i
const imageOperation = /\s*(?:[（(](?:文生图|图片编辑|图片生成\s*\/\s*编辑|WaveSpeed(?: AI)?)[）)]|文生图|图片编辑|图片生成\s*\/\s*编辑)\s*$/gi

// Only change legacy names at the display boundary, leaving saved model codes intact.
export const hubModelLabel = (value: string) => crbDisplayText(value
  .replace(/^(?:Hi\s+)*(?:(?:Hi\s?Speed|RedBear Hub) seedance2\.5|Seedance 2\.5 · HiSpeed)$/i, `${crbSite} · seedance2.5`)
  .replace(/\b(?:Hi\s+)*Hi\s?Speed\b/gi, crbSite))

export function hiModelName(value: string | null | undefined): string {
  const name = hubModelLabel((value || '').trim()).replace(/^(?:Hi(?=\s|[A-Z0-9\u4e00-\u9fff])\s*)+/, '')
    .replace(/\s*[·・|｜]?\s*特价按(?:次|秒)/g, '').trim()
  return name
}

export function modelDisplayLabel(value: string | null | undefined): string {
  const raw = (value || '').trim()
  if (modelLabels[raw.toLowerCase()]) return modelLabels[raw.toLowerCase()]!
  const name = hubModelLabel(raw).replace(/^(?:Hi(?=\s|[A-Z0-9\u4e00-\u9fff])\s*)+/, '')
  return hiModelName(unbrandedModelLabel(name))
}

/** Old catalogues mix billing details with requirements in the same note. */
export function modelParameterNotes(notes: string[]): string[] {
  const internalDetails = /成本|计价|计费|定价|售价|原价|报价|实扣|支出|结算|费用|收费|退款|退回|积分|\d\s*元|[¥￥]|CNY|同价|后台优先级|高峰期|排队|待供应商修复|各渠道支持组合不同|提交前校验/i
  return [...new Set(notes.flatMap(note => note
    .split(/[；;。\n]+/)
    .map(part => crbDisplayText(part.trim()))
    .filter(part => part && !internalDetails.test(part))))]
}

function unbrandedModelLabel(value: string | null | undefined): string {
  const raw = (value || '').trim()
  if (!raw) return ''
  if (modelLabels[raw.toLowerCase()]) return modelLabels[raw.toLowerCase()]!
  const name = raw.replace(providerPrefix, '').replace(imageOperation, '').trim()
  const known = modelLabels[name.toLowerCase()]
  if (known) return known
  // Catalog names and old billing snapshots are not always UI aliases.
  const normalized = name.replace(/[_-]+/g, ' ').replace(/\s+/g, ' ')
  const seedance = /^seedance\s*(2)[ .](0|5)(?:\s+(fast|mini))?$/i.exec(normalized)
  if (seedance) return `Seedance${seedance[1]}.${seedance[2]}${seedance[3] ? ` ${seedance[3].toLowerCase()}` : ''}`
  if (/^minimax\s+h3$/i.test(normalized)) return 'MiniMax H3'
  const imageVersion = /^(?:gpt )?image ?2[ .]([56])(?: text to image| image edit| edit)?$/i.exec(normalized)
  if (imageVersion) return `Image2.${imageVersion[1]}`
  if (/^(?:gpt )?image ?2(?: text to image| image edit| edit)?$/i.test(normalized)) return 'Image2'
  if (/^nano banana 3(?: text to image| image edit| edit)?$/i.test(normalized)) return 'Nano Banana 3'
  if (/^nano banana 2[ .]1(?: text to image| image edit| edit)?$/i.test(normalized)) return 'Nano Banana 2.1'
  if (/^muse image(?: text to image| image edit| edit)?$/i.test(normalized)) return 'Muse Image'
  if (/^nano banana(?: (2|pro))?(?: text to image| image edit| edit)?$/i.test(normalized)) {
    const family = /^nano banana(?: (2|pro))?/i.exec(normalized)?.[1]?.toLowerCase()
    return family ? `Nano Banana ${family}` : 'Nano Banana'
  }
  return name
}

const escapeRegExp = (value: string) => value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
const codePattern = new RegExp(`(?<![\\w/-])(?:${Object.keys(modelLabels).filter(key => key.includes('-')).sort((a, b) => b.length - a.length).map(escapeRegExp).join('|')})(?![\\w/-])`, 'gi')

/** Normalize model mentions at the display boundary without hiding the error reason. */
export function modelDisplayText(value: string | null | undefined): string {
  return hubModelLabel((value || '').replace(codePattern, match => modelDisplayLabel(match)))
    .replace(/\b(?:(?:WaveSpeed(?: AI)?|Azure(?: OpenAI)?)\s+)?(?:GPT\s+)?Image\s*2(?:\.5)?\b(?![.\d])(?:\s+(?:image edit|text to image|edit)\b)?/gi, match => modelDisplayLabel(match))
    .replace(/\b(?:WaveSpeed(?: AI)?\s+)?Nano Banana(?: (?:3|2\.1|2|pro))?(?: edit)?\b/gi, match => modelDisplayLabel(match))
    .replace(/(?<![\w/-])(?:(?:RayiX|Oasis|Doubao|火山引擎方舟|火山引擎|移动云|豆包)\s+)*(?:Seedance\s*2\.[05](?:\s+(?:fast|mini))?|MiniMax\s+H3)(?![\w./-])/gi, match => modelDisplayLabel(match))
    .replace(/\b(?:Hi\s+)+(?=www\.aicrb\.com\b|Image2|Nano Banana|Seedance|MiniMax|Midjourney|Muse Image)/g, '')
}
