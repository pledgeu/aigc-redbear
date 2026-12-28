// The generated line is ordinary prompt text so saved drafts also run in older clients.
export const cameraFields = [
  { key: 'body', label: '机身', options: ['Sony Venice', 'ARRI ALEXA 35', 'ARRI ALEXA 65', 'RED V-RAPTOR', 'Panavision DXL2', 'Arricam LT', 'ArriFlex 435', 'IMAX Keighley', 'IMAX Film Camera'] },
  { key: 'lens', label: '镜头', options: ['ZEISS Ultra Prime', 'ARRI Signature Prime', 'Canon K-35', 'Cooke S4', 'Cooke Panchro', 'Cooke SF 1.8x', 'Helios', 'Panavision C-series', 'Panavision Primo', 'Hawk Class X'] },
  { key: 'focal', label: '焦距', options: ['8 mm', '14 mm', '24 mm', '35 mm', '50 mm', '75 mm', '125 mm'] },
  { key: 'aperture', label: '光圈', options: ['f/1.4', 'f/4', 'f/11'] },
] as const

export type CameraSettings = Record<typeof cameraFields[number]['key'], string>

// Values used by previous drafts remain editable in the option picker.
export const additionalCameraOptions = {
  body: ['Sony VENICE 2'],
  lens: ['Cooke S4/i', '球面定焦镜头', '变形宽银幕镜头', '复古柔焦镜头', '微距镜头'],
  focal: ['18 mm', '85 mm', '135 mm'],
  aperture: ['f/2', 'f/2.8', 'f/5.6', 'f/8', 'f/16'],
} as const

export const emptyCameraSettings = (): CameraSettings => ({ body: '', lens: '', focal: '', aperture: '' })

export const defaultCameraSettings: CameraSettings = {
  body: 'IMAX Film Camera', lens: 'ZEISS Ultra Prime', focal: '24 mm', aperture: 'f/1.4',
}

export function rememberedCameraSettings(value: unknown): CameraSettings {
  if (!value || typeof value !== 'object') return { ...defaultCameraSettings }
  const stored = value as Record<string, unknown>
  const settings = emptyCameraSettings()
  for (const { key, options } of cameraFields) {
    settings[key] = [...options, ...additionalCameraOptions[key]].find(option => option === stored[key]) || ''
  }
  return cameraInstruction(settings) ? settings : { ...defaultCameraSettings }
}

export function cameraInstruction(settings: CameraSettings) {
  const phrases = cameraFields.flatMap(({ key, label }) => settings[key] ? [label + ' ' + settings[key]] : [])
  return phrases.length ? '摄影设定：' + phrases.join('，') + '。' : ''
}

function parseCameraLine(line: string) {
  if (!line.startsWith('摄影设定：')) return
  const end = line.indexOf('。')
  if (end < 0) return
  const settings = emptyCameraSettings()
  const parts = line.slice('摄影设定：'.length, end).split('，')
  for (const { key, label, options } of cameraFields) {
    settings[key] = [...options, ...additionalCameraOptions[key]].find(option => parts.includes(label + ' ' + option)) || ''
  }
  if (cameraInstruction(settings) === line.slice(0, end + 1)) return settings
}

// Users may keep typing on the same line or paste a second copy of a preset.
const cameraSentences = /摄影设定：[^。\n]*?。/g

export function readCameraSettings(prompt: string) {
  for (const [sentence] of prompt.matchAll(cameraSentences)) {
    const settings = parseCameraLine(sentence)
    if (settings) return settings
  }
}

export function applyCameraSettings(prompt: string, settings: CameraSettings) {
  let found = false
  const instruction = cameraInstruction(settings)
  const lines = prompt.split('\n').flatMap(line => {
    const updated = line.replace(cameraSentences, sentence => {
      if (!parseCameraLine(sentence)) return sentence
      const replacement = found ? '' : instruction
      found = true
      return replacement
    })
    return updated || !line ? [updated] : []
  })
  if (!found && instruction) return [prompt, instruction].filter(Boolean).join('\n')
  return lines.join('\n')
}
