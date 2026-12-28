import { isHubSeedance25 } from '../../../shared/lib/hub-model.ts'
import type {
  CanvasNodeType
} from '../../../entities/canvas/model/types'

export type PromptCommandKind =
  | '时间'
  | '镜头'
  | '运镜'
  | '速度'

export type VideoReferenceMode =
  | 'first_frame'
  | 'first_last'
  | 'omni_reference'

export type VideoGenerationMode = VideoReferenceMode
  | 'video_edit'
  | 'video_extend'
  | 'director'
  | 'text_to_video'

export const imageModelOptions = [
  'Seedream5.0 Pro',
  'Seedream5.0 Lite',
  'Nano Banana',
  'Nano Banana pro',
  'Nano Banana 2',
  'Nano Banana 2.1',
  'Nano Banana 2.1 edit',
  'Midjourney',
  'Midjourney 风格参考',
  'Muse Image',
  'Muse Image edit',
  'Nano Banana edit',
  'Nano Banana pro edit',
  'Nano Banana 2 edit',
  'Image2',
  'Image2 edit',
  'Image2.5',
  'Image2.5 edit',
  'Image2.6',
  'Image2.6 edit',
  'Grok 2 Image',
  'Grok Image',
  'Grok Image Quality',
  'Grok Image（WaveSpeed）',
  'Grok Image Quality（WaveSpeed）'
]

export const videoModelOptions = [
  'seedance2.5',
  'seedance2-5',
  'seedance2-5-全参',
  'SD2.5',
  'Seedance2.0',
  'Seedance2.5',
  '百炼 Kling V3',
  '百炼 Kling V3 Omni',
  'Kling 4.0',
  'Wan 3.0',
  'Wan 2.2 Animate Mix',
  'Grok Video',
  'Grok Video（WaveSpeed）',
  'MiniMax H3',
  'RayiX MiniMax H3',
  'HappyHorse 1.1 T2V',
  'HappyHorse 1.1 I2V',
  'HappyHorse 1.1 R2V',
  'HappyHorse Video Edit'
]

export const musicEmotionOptions = [
  { label: '无', value: '' },
  { label: '高兴', value: 'happy' },
  { label: '悲伤', value: 'sad' },
  { label: '愤怒', value: 'angry' },
  { label: '害怕', value: 'fear' },
  { label: '厌恶', value: 'disgust' },
  { label: '惊讶', value: 'surprise' },
  { label: '中性', value: 'neutral' },
  { label: '低语', value: 'whisper' }
]
export const audioOutputFormats = [
  'mp3',
  'wav',
  'pcm',
  'ogg',
  'opus'
]
export const audioSampleRates = [
  8000,
  16000,
  22050,
  24000,
  32000,
  44100,
  48000
]
export const audioBitRates = [
  32000,
  64000,
  128000,
  192000
]
export const defaultSystemSpeaker = (
  'zh_female_vv_uranus_bigtts'
)
export const defaultClonedSpeaker = 'S_fHtpgP392'
export const personalMentionFolders = [
  '收藏',
  '恋人',
  '角色'
]
export const teamMentionFolders = [
  '角色',
  '场景',
  '道具',
  '风格',
  '音效',
  'Others'
]
export const promptMentionCommands: PromptCommandKind[] = [
  '时间',
  '镜头',
  '运镜',
  '速度'
]
export const promptCommandOptions: Record<
  Exclude<PromptCommandKind, '时间'>,
  string[]
> = {
  镜头: [
    '特写',
    '近景',
    '中景',
    '全景',
    '大远景',
    '过肩镜头',
    '第一人称视角'
  ],
  运镜: [
    '静止',
    '手持',
    '推镜头',
    '拉镜头',
    '向左平摇',
    '向右平摇',
    '向上垂直摇',
    '向下垂直摇',
    '向前推进',
    '向后拉远',
    '向左平移',
    '向右平移',
    '摇臂上升',
    '摇臂下降',
    '跟随镜头',
    '环绕镜头',
    '无人机航拍',
    '360度旋转'
  ],
  速度: [
    '自动',
    '慢动作',
    '逐渐加速',
    '闪入',
    '闪出',
    '子弹时间',
    '英雄时刻'
  ]
}

export const audioWaveformBars = [
  58, 82, 46, 70, 92, 54, 76, 42,
  68, 88, 51, 63, 39, 55, 81, 96,
  67, 43, 72, 90, 48, 62, 85, 57,
  74, 45, 69, 93, 52, 78, 41, 66,
  87, 59, 73, 44, 64, 91, 50, 80,
  56, 71, 40, 61, 84, 49, 75, 53
]

export const imageRatios = [
  '21:9',
  '2:1',
  '16:9',
  '4:3',
  '1:1',
  '3:4',
  '9:16'
]
export const videoRatios = [
  '21:9',
  '16:9',
  '4:3',
  '1:1',
  '3:4',
  '9:16'
]
export const imageQualities = ['1k', '2k', '4k']
export const videoResolutions = [
  '480p',
  '720p',
  '768p',
  '1080p',
  '2k',
  '4k'
]
export const videoDurations = Array.from(
  { length: 12 },
  (_, index) => index + 4
)
export const imageModes = [
  { label: '图片生成', value: 'generate' },
  { label: '图片编辑', value: 'edit' }
]
export const videoReferenceModes: Array<{
  label: string
  value: VideoReferenceMode
  disabled?: boolean
}> = [
  { label: '首帧参考', value: 'first_frame' },
  { label: '首尾帧', value: 'first_last' },
  { label: '全能参考', value: 'omni_reference' }
]
export const videoGenerationModes: Array<{
  label: string
  value: VideoGenerationMode
  hint: string
}> = [
  { label: '全能参考', value: 'omni_reference', hint: '图片、视频和音频作为全能参考素材' },
  { label: '图生视频', value: 'first_frame', hint: '第 1 张图片作为视频首帧' },
  { label: '首尾帧', value: 'first_last', hint: '第 1、2 张图片分别作为首帧和尾帧' },
  { label: '视频编辑', value: 'video_edit', hint: '编辑 1 个参考视频，可同时使用参考图片' },
  { label: '视频延长', value: 'video_extend', hint: '从 1 个参考视频的结尾自然续接' },
  { label: '导演模式', value: 'director', hint: '按提示词设计镜头，可使用最多 6 张参考图' },
  { label: '文生视频', value: 'text_to_video', hint: '只提交提示词，不提交参考素材' }
]
export const assetLibraryKinds: Array<{
  key: 'all' | 'image' | 'video' | 'audio'
  text: string
}> = [
  { key: 'all', text: '全部' },
  { key: 'image', text: '图片' },
  { key: 'video', text: '视频' },
  { key: 'audio', text: '音频' }
]

export const imageModelCapabilities: Record<
  string,
  { text: boolean; reference: boolean }
> = {
  'Seedream5.0 Pro': { text: true, reference: true },
  'Seedream5.0 Lite': { text: true, reference: true },
  'Nano Banana': { text: true, reference: false },
  'Nano Banana pro': { text: true, reference: false },
  'Nano Banana 2': { text: true, reference: false },
  'Nano Banana edit': { text: false, reference: true },
  'Nano Banana pro edit': {
    text: false,
    reference: true
  },
  'Nano Banana 2 edit': {
    text: false,
    reference: true
  },
  'Image2': { text: true, reference: false },
  'Image2 edit': {
    text: false,
    reference: true
  },
  'Image2.6': { text: true, reference: false },
  'Image2.6 edit': { text: false, reference: true },
  'Image2.5': { text: true, reference: false },
  'Image2.5 edit': {
    text: false,
    reference: true
  },
  'Grok 2 Image': { text: true, reference: false },
  'Grok Image': { text: true, reference: true },
  'Grok Image Quality': { text: true, reference: true },
  'Grok Image（WaveSpeed）': { text: true, reference: true },
  'Grok Image Quality（WaveSpeed）': { text: true, reference: true }
}

type VideoCapability = {
  modes: Array<
    't2v' | 'i2v' | 'r2v' | 'v2v' | 'any'
  >
  resolutions: string[]
  durations: number[] | null
  generateAudio: boolean
  usageNotes?: string[]
}

const videoDurationsFromThree = Array.from(
  { length: 13 },
  (_, index) => index + 3
)

export const videoModelCapabilities: Record<
  string,
  VideoCapability
> = {
  'seedance2.5': {
    modes: ['t2v', 'r2v'], resolutions: ['480p', '720p', '1080p'],
    durations: Array.from({ length: 27 }, (_, index) => index + 4), generateAudio: false,
    usageNotes: ['4–30秒']
  },
  'seedance2-5': {
    modes: ['t2v', 'r2v'], resolutions: ['480p', '720p'],
    durations: Array.from({ length: 26 }, (_, index) => index + 5), generateAudio: false,
    usageNotes: ['5–30秒', '最多30张参考图、10个参考音频；不支持参考视频和首尾帧']
  },
  'seedance2-5-全参': {
    modes: ['t2v', 'r2v'], resolutions: ['480p', '720p', '1080p'],
    durations: Array.from({ length: 27 }, (_, index) => index + 4), generateAudio: false,
    usageNotes: ['4–30秒', '最多30张图片、10个参考视频、10个参考音频；仅支持普通参考']
  },
  'SD2.5': {
    modes: ['t2v', 'r2v'], resolutions: ['480p', '720p'],
    durations: Array.from({ length: 26 }, (_, index) => index + 5), generateAudio: false,
    usageNotes: ['5–30秒', '最多30张参考图、10个参考音频；不支持参考视频和首尾帧']
  },
  'Seedance2.0': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p', '4k'],
    durations: videoDurations,
    generateAudio: true
  },
  'Seedance2.0 fast': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p', '4k'],
    durations: videoDurations,
    generateAudio: true
  },
  'Seedance2.0 mini': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p', '4k'],
    durations: videoDurations,
    generateAudio: true
  },
  'Seedance2.5': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p', '4k'],
    durations: Array.from({ length: 27 }, (_, index) => index + 4),
    generateAudio: true,
    usageNotes: ['最多支持 30 张图片、10 个参考视频和 10 个参考音频']
  },
  '移动云 Seedance2.0': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p'],
    durations: videoDurations,
    generateAudio: true
  },
  'Oasis Seedance2.0': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p', '4k'],
    durations: videoDurations,
    generateAudio: true
  },
  'Kling 4.0': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['720p', '1080p'],
    durations: Array.from({ length: 28 }, (_, index) => index + 3),
    generateAudio: false,
    usageNotes: ['首帧或首尾帧沿用图片比例；声音需求请写入提示词', '最多10张图片、5段视频；视频合计3–30秒']
  },
  '百炼 Kling V3': {
    modes: ['t2v', 'i2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: true,
    usageNotes: ['首帧或首尾帧模式沿用输入图片比例，不可另选比例']
  },
  '百炼 Kling V3 Omni': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: true,
    usageNotes: [
      '首帧或首尾帧模式沿用输入图片比例，不可另选比例',
      '参考视频不少于3秒；使用参考视频时生成时长为3–10秒'
    ]
  },
  'Wan 2.2 Animate Mix': {
    modes: ['v2v'],
    resolutions: ['720p'],
    durations: null,
    generateAudio: false,
    usageNotes: [
      '必须同时提供1张人物参考图和1段参考视频',
      '固定输出720P，比例与时长继承参考视频'
    ]
  },
  'Wan 3.0': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['480p', '720p', '1080p'],
    durations: Array.from({ length: 29 }, (_, index) => index + 2),
    generateAudio: true,
    usageNotes: [
      '支持最长30秒；输入视频与输出视频总时长不超过30秒',
      '首帧/首尾帧模式不能与参考素材混用'
    ]
  },
  'Grok Video（WaveSpeed）': {
    modes: ['t2v', 'i2v', 'r2v'],
    resolutions: ['480p', '720p'],
    durations: [6, 10],
    generateAudio: false,
    usageNotes: ['仅支持单首帧或最多7张参考图；不支持尾帧，图生视频沿用输入比例']
  },
  'Grok Video': {
    modes: ['t2v', 'i2v'],
    resolutions: ['480p', '720p'],
    durations: videoDurationsFromThree,
    generateAudio: false
  },
  'RayiX MiniMax H3': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['768p'], durations: videoDurations, generateAudio: false,
    usageNotes: ['仅支持768P档位']
  },
  'MiniMax H3': {
    modes: ['t2v', 'i2v', 'r2v', 'v2v'],
    resolutions: ['768p', '2k'],
    durations: videoDurations,
    generateAudio: false
  },
  'HappyHorse 1.1 T2V': {
    modes: ['t2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: false
  },
  'HappyHorse 1.1 I2V': {
    modes: ['i2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: false,
    usageNotes: ['首帧生视频沿用输入图片比例，不可另选比例']
  },
  'HappyHorse 1.1 R2V': {
    modes: ['r2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: false
  },
  'HappyHorse T2V': {
    modes: ['t2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: false
  },
  'HappyHorse I2V': {
    modes: ['i2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: false,
    usageNotes: ['首帧生视频沿用输入图片比例，不可另选比例']
  },
  'HappyHorse R2V': {
    modes: ['r2v'],
    resolutions: ['720p', '1080p'],
    durations: videoDurationsFromThree,
    generateAudio: false
  },
  'HappyHorse Video Edit': {
    modes: ['v2v'],
    resolutions: ['720p', '1080p'],
    durations: null,
    generateAudio: false,
    usageNotes: ['比例与时长由输入视频决定，不可另行设置']
  }
}
// These catalog routes accept audio and video in reference mode without video editing.
export const isSeedance25OmniModel = (code: string) =>
  code === 'dreamkey-seedance-2-5' || isHubSeedance25(code)

export const audioReferenceVideoModels = new Set([
  'token6688-stable-happywan', 'alibailian-happywan', 'alibailian-happywan-prime', 'Hi HappyWan', 'Hi HappyWan 快速版',
  'token6688-stable-seedance-2-0', 'Hi SD2.0', 'token6688-stable-seedance-2-0-fast', 'Hi SD2.0-fast', 'token6688-stable-seedance-2-0-mini', 'Hi SD2.0-mini', 'token6688-stable-seedance-2-0-promo-fast', 'Hi SD2.0 · 按秒 Fast', 'token6688-stable-seedance-2-0-promo-mini', 'Hi SD2.0 · 按秒 Mini', 'token6688-stable-seedance-2-0-special-full', 'Hi SD2.0 · 15秒满血', 'token6688-stable-seedance-2-0-special-fast', 'Hi SD2.0 · 15秒 Fast', 'token6688-stable-seedance-2-0-special-mini', 'Hi SD2.0 · 15秒 Mini', 'token6688-stable-seedance-2-5-special', 'Hi seedance2.5 · 30秒', 'token6688-stable-seedance-2-5-special-flash', 'Hi seedance2.5 · 30秒 Flash',
  'token6688-kling-v4', 'Kling 4.0（AI工坊）',
  'token6688-seedance-2-5-promo', 'Seedance 2.5 · 特价按秒（AI工坊）',
  'token6688-seedance-2-5-special', 'Seedance 2.5 · 特价按次（AI工坊）',
  'token6688-wan-3-0', 'Wan 3.0（AI工坊）',
  'magi-2', 'MAGI-2', 'magi-2-special', 'MAGI-2 特价按次',
  'seedance2.5（备用）',
  'xiaojuzi-seedance-2-5-stable',
  'seedance2--5',
  'xiaojuzi-seedance-2-5-480p-a1',
  'seedance2.5',
  'seedance2-5',
  'seedance2-5-全参',
  'Vega Video Pro 1.0',
  'Vega Video Pro 1.5',
  'SD2.5',
  'Seedance2.0',
  'Seedance2.5',
  'MiniMax H3',
  'RayiX MiniMax H3'
])

// Generic i2v capability does not imply support for an end frame.
const firstLastFrameModelCodes = new Set([
  'wand-vega-video-1-0-pro', 'wand-vega-video-1-5-pro',
  'jinchuan-seedance-2-5', 'jinchuan-seedance-2-0', 'jinchuan-kling-4',
  'doubao-seedance-2-0', 'doubao-seedance-2-0-fast',
  'doubao-seedance-2-0-mini', 'doubao-seedance-2-5',
  'moma-seedance-2-0', 'rayix-seedance-2-0', 'oasis-seedance-2-0',
  'kling-3-0', 'kling-4-0', 'kling-v3', 'kling-v3-omni', 'wan3-0-video', 'minimax-h3', 'osprey-minimax-h3', 'rayix-minimax-h3', 'tencent-minimax-h3', 'tencent-minimax-h3-max'
])

export const getSupportedVideoGenerationModes = (
  modelValue: string,
  modelCode: string,
  catalogModes?: readonly string[]
): VideoGenerationMode[] => {
  // HappyHorse's picker represents the T2V/I2V/R2V family. Its runtime
  // variant is resolved after choosing a mode.
  if (modelCode.startsWith('happyhorse-') && !modelCode.endsWith('-video-edit')) {
    return ['omni_reference', 'first_frame', 'text_to_video']
  }
  const modes = catalogModes ?? videoModelCapabilities[modelValue]?.modes ?? []
  const has = (...values: string[]) => values.some((value) => modes.includes(value))
  return videoGenerationModes.flatMap(({ value }) => {
    if ((modelCode.startsWith('jinchuan-') || modelCode.startsWith('magi-2')) && ['video_edit', 'video_extend'].includes(value)) return []
    if (modelCode.startsWith('token6688-') && value === 'video_edit' && !['token6688-stable-seedance-2-0', 'token6688-stable-seedance-2-0-fast', 'token6688-stable-seedance-2-0-mini'].includes(modelCode)) return []
    if (modelCode === 'kling-4-0' && value === 'video_extend') return []
    const supported = value === 'text_to_video'
      ? has('text_to_video', 't2v')
      : value === 'first_frame'
        ? has('image_to_video', 'i2v', 'first_frame')
        : value === 'first_last'
          ? has('first_last', 'first_last_frame')
            || (has('image_to_video', 'i2v') && firstLastFrameModelCodes.has(modelCode))
          : value === 'omni_reference'
            ? has('reference_to_video', 'r2v', 'omni_reference')
            : value === 'video_edit'
              ? has('video_to_video', 'v2v', 'video_edit')
              : value === 'director' ? has('director') : has('video_extend')
    return supported ? [value] : []
  })
}

export const nodeDefinitions: Record<
  CanvasNodeType,
  {
    name: string
    icon: string
    inputs: string[]
    outputs: string[]
    placeholder: string
  }
> = {
  scene3d: {
    name: '3D Make', icon: 'ph-cube',
    inputs: ['prompt', 'reference_images'], outputs: ['output'],
    placeholder: '描述想创建或修改的 3D 场景、材质、光影和镜头运动…'
  },
  text: {
    name: 'Text',
    icon: 'ph-text-align-left',
    inputs: ['input', 'reference_images'],
    outputs: ['output', 'prompt_desc'],
    placeholder: '输入提示词、分镜描述或要传给下游的文本'
  },
  image: {
    name: 'Image',
    icon: 'ph-image-square',
    inputs: ['prompt', 'reference_images'],
    outputs: [
      'image_url',
      'cdn',
      'reference_images',
      'output'
    ],
    placeholder: '可直接文字生图，或上传图片，输入文字指令对图片进行编辑，如：移除路边小雪堆'
  },
  video: {
    name: 'Video',
    icon: 'ph-video-camera',
    inputs: [
      'prompt',
      'reference_images',
      'video_url',
      'audio_url'
    ],
    outputs: ['video_url', 'task_id', 'output'],
    placeholder: '可直接文字生成视频，或上传图片，输入文字指令让画面动起来'
  },
  music: {
    name: 'Music',
    icon: 'ph-music-notes',
    inputs: ['prompt', 'video_url'],
    outputs: ['audio_url', 'output'],
    placeholder: '输入要合成的文字...'
  }
}
