import type { CanvasNode } from '../../../entities/canvas/model/types'
import { getGenerationCreditCost } from '../../generation-task/model/pricing.ts'
import { getSupportedVideoGenerationModes } from './generation-catalog.ts'
import type { GenerationPricingPolicy, EnabledModel } from '../../../entities/generation-model/model/catalog'

export type ReplacementMedia = { url: string; name: string; nodeId?: string; duration?: number; width?: number; height?: number }
export type ElementReplacementDraft = {
  mode: 'replace' | 'motion'
  video?: ReplacementMedia
  images: ReplacementMedia[]
  autoGenerate?: boolean
  sameProduct?: boolean
  productOverviewUrl?: string
  prompt: string
  model: string
  resolution: string
  duration?: number
  ratio?: string
}
export const isElementReplacement = (node?: CanvasNode) => node?.config.output_mode === 'element_replacement'
const isH3 = (code: string) => ['minimax-h3', 'osprey-minimax-h3', 'rayix-minimax-h3', 'tencent-minimax-h3'].includes(code)
export const replacementResolutions = (model?: EnabledModel) =>
  (model?.capabilities.resolutions || []).filter(value => value.toLowerCase() !== '4k')

export function replacementImageLimit(model?: EnabledModel) {
  const caps = model?.capabilities
  return Math.max(0, Math.min(caps?.max_reference_images ?? 0, (caps?.max_reference_materials ?? Infinity) - 1,
    model?.code === 'kling-v3-omni' ? 4 : 30))
}

export const replacementModels = (models: EnabledModel[]) => models.filter(model =>
  model.model_type === 'video' && !model.is_hidden && model.code !== 'video-subtitle-erase'
  && model.capabilities.modes?.some(mode => mode === 'video_to_video' || mode === 'video_edit')
  && model.capabilities.max_reference_videos !== 0 && replacementImageLimit(model) > 0
  && replacementResolutions(model).length > 0)

export function replacementModelSettings(model: EnabledModel, preferred: string) {
  const resolutions = replacementResolutions(model)
  return { model: model.code, resolution: resolutions.includes(preferred) ? preferred : resolutions[0] || '' }
}

export function defaultReplacementModel(models: EnabledModel[]) {
  return models.find(model => model.code === 'minimax-h3') || models.find(model => isH3(model.code)) || models[0]
}

function replacementGenerationMode(draft: ElementReplacementDraft, model: EnabledModel) {
  const modes = getSupportedVideoGenerationModes(model.code, model.code, model.capabilities.modes)
  if (draft.mode === 'replace' && ['doubao-seedance-2-5', 'kling-4-0'].includes(model.code)) return 'video_edit'
  return modes.includes('omni_reference') ? 'omni_reference' : 'video_edit'
}

export function replacementOutputOptions(draft: ElementReplacementDraft, model?: EnabledModel) {
  if (!model || (model.code === 'doubao-seedance-2-5' && draft.mode === 'replace')) {
    return { durations: [], ratios: [] }
  }
  const caps = model.capabilities
  const inputSeconds = Number(draft.video?.duration) || 0
  const durations = (caps.durations || []).filter(seconds =>
    (model.code !== 'kling-v3-omni' || seconds <= 10)
    && (model.code !== 'wan3-0-video' || seconds + inputSeconds <= 30))
  return { durations, ratios: (caps.ratios || []).filter(ratio => ratio !== 'adaptive') }
}

export function replacementEstimate(draft: ElementReplacementDraft, model: EnabledModel, policy?: GenerationPricingPolicy | null) {
  if (!replacementResolutions(model).includes(draft.resolution)) return null
  const sourceSeconds = Number(draft.video?.duration)
  const sample = !Number.isFinite(sourceSeconds) || sourceSeconds <= 0
  const durations = model.capabilities.durations
  const seconds = sample ? (durations?.includes(5) ? 5 : durations?.[0] || 5) : sourceSeconds
  const count = Math.max(1, draft.images.length)
  const mode = replacementGenerationMode(draft, model)
  const duration = draft.duration ?? (model.code === 'doubao-seedance-2-5' && mode === 'video_edit'
    ? Math.ceil(seconds) : Math.round(seconds))
  const points = getGenerationCreditCost('video', model.code, draft.resolution, duration, count, {
    pricingPolicy: policy, pricingConfig: model.pricing_config, inputVideoDuration: seconds,
    params: {
      ...model.default_params,
      ratio: draft.ratio ?? model.default_params?.ratio,
      generation_mode: mode,
      generate_audio: model.capabilities.parameters?.includes('generate_audio')
        ? model.code !== 'kling-v3-omni' : undefined
    },
    inputRoles: ['reference_video', ...Array<string>(count).fill('reference_image')]
  })
  return { points, seconds, outputSeconds: duration, count, sample }
}
export const replacementDraft = (node: CanvasNode): ElementReplacementDraft => ({
  mode: 'replace', images: [], prompt: '', model: 'minimax-h3', resolution: '768p',
  ...node.config.elementReplacement
})
export const isReplacementMediaUrl = (url?: string) => /^(https?:\/\/|\/api\/upload\/(content\/|image-content|media-content))/i.test(url || '')
// Old drafts and the editor share the same human-readable image numbers.
export const replacementMentionPattern = /图片[ \t]*(\d+)/g
const removedMention = '【图片已移除】'

export function removeReplacementImage(draft: ElementReplacementDraft, index: number) {
  const prompt = draft.prompt.replace(replacementMentionPattern, (token, digits: string) => {
    const number = Number(digits)
    if (number === index + 1) return removedMention
    if (number > index + 1 && number <= draft.images.length) return `图片${number - 1}`
    return token
  })
  const images = draft.images.filter((_, i) => i !== index)
  return { images, prompt, ...(draft.images[index]?.url === draft.productOverviewUrl ? { productOverviewUrl: undefined } : {}) }
}

export function productOverviewIndex(draft: ElementReplacementDraft) {
  return draft.images.length === 1 ? 0 : draft.images.findIndex(image => image.url === draft.productOverviewUrl)
}

export function replacementExample(draft: ElementReplacementDraft) {
  if (draft.mode === 'motion') return '将视频中的人物换成图片1中的角色，复现原视频的动作、节奏和运镜。'
  if (draft.sameProduct) {
    const index = productOverviewIndex(draft)
    const reference = index >= 0 ? `图片${index + 1}` : '商品实拍图'
    return `把视频里演示的商品整体换成${reference}中的实物，保留原视频的使用动作、背景和运镜。`
  }
  const outfits = Array.from({ length: Math.max(1, draft.images.length) }, (_, i) => `图片${i + 1}`)
  return outfits.length === 1
    ? '将视频中人物的衣服换成图片1中的服装，保留人物的脸和动作。'
    : `跟随原视频的换装节点，依次给人物穿上${outfits.join('、')}中的服装，每一套都清晰展示，保留人物的脸和动作。`
}

export function replacementError(draft: ElementReplacementDraft, models: EnabledModel[]): string {
  const model = replacementModels(models).find(item => item.code === draft.model)
  if (!model) return '当前模型未启用，请选择可用的视频模型。'
  if (!isReplacementMediaUrl(draft.video?.url)) return '请上传或选择一个参考视频。'
  const duration = Number(draft.video?.duration)
  if (!Number.isFinite(duration) || duration <= 0) return '正在读取视频时长，请等待加载完成；若读取失败，请重新上传。'
  const seedanceEdit = model.code === 'doubao-seedance-2-5' && draft.mode === 'replace'
  const minimum = Math.max(model.capabilities.min_input_video_duration_seconds ?? 0, seedanceEdit ? 4 : 0)
  const maximum = Math.min(model.capabilities.max_input_video_duration_seconds ?? Infinity,
    model.capabilities.max_reference_video_total_duration_seconds ?? Infinity, seedanceEdit ? 30 : Infinity)
  if (duration < minimum || duration > maximum) {
    const range = Number.isFinite(maximum) ? `${minimum}–${maximum} 秒` : `至少 ${minimum} 秒`
    return `该模型要求原片为 ${range}，请更换或裁剪视频。`
  }
  const { durations, ratios } = replacementOutputOptions(draft, model)
  if (draft.duration !== undefined && !durations.includes(draft.duration)) return '请选择该模式支持的输出时长。'
  if (draft.duration === undefined && durations.length && !durations.includes(Math.round(duration))) {
    return `原片时长无法匹配该模型的输出档位，请选择 ${durations[0]}–${durations.at(-1)} 秒的输出时长。`
  }
  if (draft.ratio !== undefined && !ratios.includes(draft.ratio)) return '请选择该模式支持的画面比例。'
  if (!draft.video?.width || !draft.video?.height) return '正在读取视频尺寸，请等待加载完成。'
  if (draft.video.width * draft.video.height < (model.capabilities.min_input_video_pixel_count || 0)) return '参考视频分辨率过低，请更换清晰的视频。'
  if (new Set(draft.images.map(image => image.url)).size !== draft.images.length) return '存在重复图片，请移除重复素材后再生成。'
  if (!draft.images.length) return '请至少添加一张替换素材。'
  if (draft.images.length > replacementImageLimit(model)) return `该模型最多支持 ${replacementImageLimit(model)} 张图片，请移除多余素材或切换模型。`
  if (draft.images.some(image => !isReplacementMediaUrl(image.url))) return '有素材尚未上传完成，请稍后再试。'
  if (draft.mode === 'motion' && !draft.prompt.trim()) return '请描述要迁移的动作，并使用图片编号指定对应素材。'
  if (draft.prompt.length > 5000) return '描述不能超过 5000 字。'
  if (!replacementResolutions(model).includes(draft.resolution)) return '请选择该模型支持的分辨率。'
  if (draft.prompt.includes(removedMention)) return '描述引用的图片已移除，请删除标记或替换为当前素材。'
  const mentioned = [...draft.prompt.matchAll(replacementMentionPattern)].map(match => Number(match[1]))
  if (mentioned.some(index => index < 1 || index > draft.images.length)) return '描述中的图片编号不存在，请在移除素材后更新编号。'
  return ''
}
// Canvas uses
// numbered references and can replace clothing or props as well as a person.
function cloneInstructions(draft: ElementReplacementDraft, source: string) {
  const timing = draft.duration === undefined ? '保持动作发生的时间点和停顿。'
    : '把原动作按相对时间映射到指定的输出时长，保留先后顺序和节奏。'
  return [
    `以${source}为镜头和动作时间轴，一比一复刻原视频的镜头、运镜、构图、场景、光线和转身节奏。${timing}`,
    '按镜头对齐人物的站位、大小、朝向、表情、视线、转头与手臂轨迹；对齐举起、转动、放下物品的时机、方向和与镜头的距离。只改指定元素，保留其余画面。',
    '替换人物时，以对应人物图锁定新身份与面部特征，沿用原人物的姿态、表情和口型节奏；仅换衣或物品时保留原人物身份。切镜、转身和遮挡后保持同一身份和外观。',
    '替换商品时，以对应实拍图为依据保持外轮廓、结构、比例、颜色、材质、Logo 和标签排版。手与实物自然接触，转动或遮挡后标签和部件位置保持稳定。',
    '若替换了商品且输出含声音：原片有商品口播时，在原说话时段用新商品可见或用户已确认的事实替换旧卖点，沿用语速、重音和停顿，避免叠音；没有口播时保留环境声和自然拟音。保留商品自身标识，勿新增字幕、标题、贴纸或水印。'
  ].join('\n')
}

function replacementInstructions(draft: ElementReplacementDraft, source: string) {
  if (draft.mode === 'motion') {
    return `任务：动作迁移。以${source}为动作和运镜参考，按用户给出的图片对应关系重建外观，复现动作轨迹和节奏。`
  }
  if (draft.sameProduct) {
    const index = productOverviewIndex(draft)
    const overview = index >= 0 ? `图片${index + 1}是商品全貌图` : '选用能看清整件商品轮廓的实拍照作为全貌图'
    return [
      `在${source}中每次出现指定商品的镜头里，用实拍商品整体替换原物。${overview}，按它还原外轮廓、长宽比例、部件数量、形状和连接位置。`,
      draft.images.length > 1 ? '其余图片均为同一件商品的补充视角，用各角度可见的结构、材质和标识校准对应镜头。底部或局部特写仅用于还原该部位。' : '',
      '沿用原片的机位、场景光照和动作节奏。遇到手持或操作镜头，让手与新商品的对应部位自然接触；在转动、切镜或遮挡后重现时，保持同一实物的结构与配色。'
    ].join('')
  }
  return `在${source}上完成指定替换，保留未要求改变的其余人物、背景和运镜。若要求更换整件商品，以实拍图确定商品轮廓、比例和部件连接，连同外形一起替换。共同指向一件商品的照片用于补充不同角度的细节。让目标元素的外观、纹理随原有动作和遮挡自然变化。`
}

export function buildReplacementGeneration(draft: ElementReplacementDraft, models: EnabledModel[]): Partial<CanvasNode> {
  const error = replacementError(draft, models)
  if (error) throw new Error(error)
  const model = replacementModels(models).find(item => item.code === draft.model)!
  const video = draft.video!
  const h3References = isH3(model.code) || model.code === 'tencent-minimax-h3-max'
  const source = h3References ? '<Video 1>' : '视频1'
  const product = draft.mode === 'replace' && draft.sameProduct
  const imageBindings = draft.images.map((_, index) => h3References
    ? `图片${index + 1}＝<Picture ${index + 1}>`
    : `图片${index + 1}`).join('、')
  const autoTarget = product ? '用实拍图中的商品替换原片展示的商品。'
    : '根据每张参考图的主要内容匹配原片中的对应元素：人物肖像替换对应人物，商品、服装或道具图替换同类物品。人物与商品参考同时出现时分别替换，多角度图共同描述同一主体。'
  const prompt = [
    draft.prompt.trim() ? `用户编辑要求：\n${draft.prompt.trim()}` : autoTarget,
    `原片为${source}。按输入顺序对应的替换素材：${imageBindings}。`,
    replacementInstructions(draft, source),
    ...(draft.mode === 'replace' ? [cloneInstructions(draft, source)] : []),
    ...(!product && draft.mode === 'replace' && /换装|换衣|衣服|服装|穿上/.test(draft.prompt) ? [
      '对于要求更换的服装，让指定人物实际穿上对应参考图中的款式，体现其剪裁、配色和面料。仅更换服装时，保留原片人物和环境。'
    ] : []),
    ...(!product && draft.images.length > 1 && /依次|顺序|先后|然后|轮流|逐[段个一]|接着/.test(draft.prompt) ? [
      '若要求依次替换，按描述中的先后顺序逐段展示对应素材，优先跟随用户指定的时间或原片切换点，每段持续显示该段的替换结果。'
    ] : []),
    draft.duration === undefined ? '保持原片时长。' : `输出视频时长为 ${draft.duration} 秒。`
  ].join('\n\n')
  const ratios = model.capabilities.ratios || ['16:9']
  const aspect = video.width! / video.height!
  const ratio = draft.ratio ?? ([...ratios].sort((a, b) => {
    const difference = (value: string) => { const [w, h] = value.split(':').map(Number); return Math.abs(Math.log((w! / h!) / aspect)) }
    return difference(a) - difference(b)
  })[0] || '16:9')
  const generationMode = replacementGenerationMode(draft, model)
  return {
    name: `元素替换 · ${draft.mode === 'replace' ? '元素替换' : '动作迁移'}`,
    inputs: { prompt, reference_images: draft.images.map(image => image.url),
      reference_image_roles: draft.images.map(image => ({ url: image.url, role: 'reference_image' })),
      video_url: video.url, video_urls: [video.url] },
    config: { model: model.code, generation_mode: generationMode, generation_mode_manual: true,
      ...(model.code === 'kling-v3-omni' ? { provider_options: { video_type: 'feature' }, generate_audio: false } : {}),
      ratio, duration: draft.duration ?? Math.round(video.duration!), resolution: draft.resolution },
    data: { ...(draft.ratio ? { ratioOverride: draft.ratio } : {}), promptDraft: prompt, manualReferenceAssets: draft.images.map(image => ({ ...image, kind: 'image', role: 'reference_image' })), elementReplacementSource: JSON.parse(JSON.stringify(draft)) }
  }
}
