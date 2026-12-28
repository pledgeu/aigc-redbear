import { computed, nextTick, type Ref } from 'vue'
import type { CanvasNode } from '../../../entities/canvas/model/types'
import { modelByUiValue } from '../../../entities/generation-model/model/catalog.ts'
import { getActiveGenerationPricingPolicy } from '../../../shared/api/models'
import { getGenerationCreditCost } from '../../generation-task/model/pricing'
import type { Persistence } from './image-tools/types'
import type { createCanvasModelCatalog } from './model-catalog-controller'
import type { createCanvasSkillCatalogLoader, ImageMultiGridFeatureId } from './optional-modules'
import { initializeSkillParameterDefaults } from './prompt/skill-parameters'
import type { createPromptSkillController } from './prompt/skill-controller'
import { buildCanvasSkillToken } from './prompt-document'

type ModelCatalog = ReturnType<typeof createCanvasModelCatalog>
type SkillCatalog = ReturnType<typeof createCanvasSkillCatalogLoader>
type PromptSkills = ReturnType<typeof createPromptSkillController>

export const MULTI_CAMERA_SKILL_ID = 'multi-camera-nine-grid'
export const MULTI_CAMERA_PORTRAIT_MODEL = 'Nano Banana 2 edit'
const MULTI_CAMERA_TEXT_MODEL = 'Image2 edit'
const MULTI_GRID_FEATURE_MODELS: Record<ImageMultiGridFeatureId, string> = {
  // Same-source A/B tests showed Nano preserves face and clothing identity
  // best for the fixed front/side/back character sheet.
  'character-three-view': 'Nano Banana 2 edit',
  // GPT followed the requested nine distinct camera positions more
  // completely; Nano produced an empty environment cell and severe crops.
  'multi-camera-nine-grid': 'Image2 edit',
  // Narrative grids benefit from GPT's stronger strict-layout compliance.
  'storyboard-nine-grid': 'Image2 edit',
  'super-storyboard': 'Image2 edit'
}
export const imageMultiGridFeatures: Array<{ id: ImageMultiGridFeatureId; label: string; description: string }> = [
  { id: 'character-three-view', label: '角色三视图', description: '生成角色正面、侧面、背面参考图' },
  { id: 'multi-camera-nine-grid', label: '多机位', description: '围绕同一主体生成不同镜头角度' },
  { id: 'storyboard-nine-grid', label: '九宫格分镜', description: '根据剧情生成 3×3 分镜视觉稿' },
  { id: 'super-storyboard', label: '超级故事板', description: '生成信息更完整的横版故事板海报' }
]
export const imageMultiGridPromptTemplates = {
  'character-three-view': [
    { value: 'standard', label: '标准设定', prompt: '采用标准角色设定稿排版，完整展示正面、严格侧面、严格背面，并补充脸部与关键服饰细节。' },
    { value: 'modeling', label: '建模参考', prompt: '以3D建模参考图规范输出，三个视角使用一致的正交镜头、站姿、比例、尺度与中性光照。' },
    { value: 'animation', label: '动画设定', prompt: '采用动画角色设定稿风格，突出清晰轮廓、服装结构、配色分区和可直接制作的细节。' }
  ],
  'storyboard-nine-grid': [
    { value: 'cinematic', label: '电影叙事', prompt: '采用电影分镜语言，九格依次使用建立镜头、全景、中景、近景与特写推进剧情。' },
    { value: 'commercial', label: '广告分镜', prompt: '采用商业广告分镜节奏，明确展示卖点、使用动作、情绪变化、产品特写与结束画面。' },
    { value: 'action', label: '动作场面', prompt: '采用动作场面分镜节奏，强调运动方向、动作衔接、冲突升级与清晰的空间轴线。' }
  ],
  'super-storyboard': [
    { value: 'complete', label: '完整叙事', prompt: '以高信息密度横版故事板完整呈现起因、发展、转折、高潮和结果。' },
    { value: 'cinematic', label: '电影提案', prompt: '以专业电影项目提案式故事板呈现，强化场景建立、人物关系、镜头节奏与视觉高潮。' },
    { value: 'commercial', label: '商业提案', prompt: '以商业视觉提案式故事板呈现，结构清晰、重点明确，并保持品牌级画面完成度。' }
  ]
} as const

// Multi-grid image features (three-view, multi-camera, storyboards): pricing,
// model routing, and the derived-node generation flow.

export const createImageMultiGridController = (
  options: Persistence
    & Pick<ModelCatalog, 'enabledModels'>
    & Pick<SkillCatalog, 'canvasSkillMap'>
    & Pick<PromptSkills, 'promptSkillIds'>
    & {
      imageMultiGridFeature: Ref<ImageMultiGridFeatureId | ''>
      imageMultiGridSettings: Ref<{
        characterRatio: string
        characterPromptTemplate: string
        multiCameraMode: string
        multiCameraCustomPrompt: string
        storyboardPrompt: string
        storyboardPromptTemplate: string
        superStoryboardPrompt: string
        superStoryboardPromptTemplate: string
        superStoryboardResolution: string
      }>
      imageFeatureBusyNodeId: Ref<string>
      selectedNodeId: Ref<string>
      activeNodePrompt: Ref<string>
      promptCaretOffset: Ref<number>
      persistedNodePrompt: (node: CanvasNode) => string
      parsePromptMentions: (prompt: string) => { cleanPrompt: string }
      renderPromptEditor: () => void
      ensureCanvasSkillsForAction: () => Promise<boolean>
      prepareImageSkillFeature: (source: CanvasNode, skillId: string, name: string,
        options?: { model?: string; resolution?: string; autoRun?: boolean }) => CanvasNode | undefined
      quickGenerate: (nodeId: string) => Promise<unknown>
    }
) => {
  const {
    saveCanvasState,
    scheduleRemoteSave,
    enabledModels,
    canvasSkillMap,
    promptSkillIds,
    imageMultiGridFeature,
    imageMultiGridSettings,
    imageFeatureBusyNodeId,
    selectedNodeId,
    activeNodePrompt,
    promptCaretOffset,
    persistedNodePrompt,
    parsePromptMentions,
    renderPromptEditor,
    ensureCanvasSkillsForAction,
    prepareImageSkillFeature,
    quickGenerate
  } = options

  const imageMultiGridCurrentFeature = computed(() =>
    imageMultiGridFeatures.find((item) => item.id === imageMultiGridFeature.value) || null
  )
  const imageMultiGridPreviewCellCount = computed(() => {
    if (!imageMultiGridFeature.value) return 0
    return {
      'character-three-view': 5,
      'multi-camera-nine-grid': 9,
      'storyboard-nine-grid': 9,
      'super-storyboard': 8
    }[imageMultiGridFeature.value]
  })
  const imageMultiGridResolution = computed(() =>
    imageMultiGridFeature.value === 'super-storyboard'
      ? imageMultiGridSettings.value.superStoryboardResolution
      : '2k'
  )
  const imageMultiGridModel = computed(() => {
    const prompt = imageMultiGridFeature.value === 'storyboard-nine-grid'
      ? imageMultiGridSettings.value.storyboardPrompt
      : imageMultiGridFeature.value === 'super-storyboard'
        ? imageMultiGridSettings.value.superStoryboardPrompt
        : ''
    const explicitlyNeedsText = /(保留|生成|添加|写入|写着|显示|包含|需要|准确|清晰)?[^，。；\n]{0,8}(文字|文案|标题|字幕|标语|招牌|海报字|包装字|字体|排版|Logo|logo|text|caption|typography)/i.test(prompt)
    return explicitlyNeedsText
      ? MULTI_CAMERA_TEXT_MODEL
      : imageMultiGridFeature.value
        ? MULTI_GRID_FEATURE_MODELS[imageMultiGridFeature.value]
        : MULTI_CAMERA_PORTRAIT_MODEL
  })
  const imageMultiGridCost = computed(() => {
    const pricingModel = modelByUiValue(
      enabledModels.value,
      imageMultiGridModel.value
    )
    return getGenerationCreditCost(
      'image',
      imageMultiGridModel.value,
      imageMultiGridResolution.value,
      undefined,
      0,
      {
        pricingConfig: pricingModel?.pricing_config,
        params: {
          size: imageMultiGridResolution.value,
          resolution: imageMultiGridResolution.value
        },
        pricingPolicy: getActiveGenerationPricingPolicy()
      }
    )
  })
  const canRunImageMultiGrid = computed(() => {
    if (!imageMultiGridFeature.value) return false
    if (imageMultiGridFeature.value === 'storyboard-nine-grid') {
      return Boolean(imageMultiGridSettings.value.storyboardPrompt.trim())
    }
    if (imageMultiGridFeature.value === 'super-storyboard') {
      return Boolean(imageMultiGridSettings.value.superStoryboardPrompt.trim())
    }
    if (imageMultiGridFeature.value === 'multi-camera-nine-grid' && imageMultiGridSettings.value.multiCameraMode === 'custom') {
      return Boolean(imageMultiGridSettings.value.multiCameraCustomPrompt.trim())
    }
    return true
  })

  const getImageMultiGridTemplatePrompt = (featureId: ImageMultiGridFeatureId) => {
    if (featureId === 'multi-camera-nine-grid') return ''
    const selected = featureId === 'character-three-view'
      ? imageMultiGridSettings.value.characterPromptTemplate
      : featureId === 'storyboard-nine-grid'
        ? imageMultiGridSettings.value.storyboardPromptTemplate
        : imageMultiGridSettings.value.superStoryboardPromptTemplate
    return imageMultiGridPromptTemplates[featureId].find((item) => item.value === selected)?.prompt || ''
  }

  const getImageMultiGridPreviewPosition = (index: number) => (
    ['50% 50%', '28% 42%', '72% 42%', '50% 26%', '50% 72%', '35% 58%', '65% 58%', '40% 35%', '60% 65%'][index - 1] || '50% 50%'
  )

  const hasMultiCameraSkill = (node: CanvasNode) =>
    promptSkillIds(selectedNodeId.value === node.id ? activeNodePrompt.value : persistedNodePrompt(node))
      .includes(MULTI_CAMERA_SKILL_ID)

  const multiCameraPromptNeedsTextModel = (node: CanvasNode) => {
    const priority = String(node.config.skillParameters?.[MULTI_CAMERA_SKILL_ID]?.contentPriority || 'auto')
    if (priority === 'text') return true
    if (priority === 'portrait') return false
    const prompt = selectedNodeId.value === node.id ? activeNodePrompt.value : persistedNodePrompt(node)
    const cleanPrompt = parsePromptMentions(prompt).cleanPrompt
    const withoutNegativeTextRequests = cleanPrompt.replace(
      /(不要|无需|无须|禁止|避免|去除|移除|不得|不添加|不需要)[^，。；\n]{0,12}(文字|文案|标题|字幕|标语|招牌|Logo|logo|水印|text|caption)/gi,
      ''
    )
    return /(保留|生成|添加|写入|写着|显示|包含|需要|准确|清晰)?[^，。；\n]{0,8}(文字|文案|标题|字幕|标语|招牌|海报字|包装字|字体|排版|Logo|logo|text|caption|typography)/i
      .test(withoutNegativeTextRequests)
  }

  const applyAutomaticMultiCameraModel = (node: CanvasNode) => {
    if (node.type !== 'image' || !hasMultiCameraSkill(node) || node.data?.skillModelManual) return
    const model = multiCameraPromptNeedsTextModel(node)
      ? MULTI_CAMERA_TEXT_MODEL
      : MULTI_CAMERA_PORTRAIT_MODEL
    node.config.model = model
    node.config.imageEditMode = 'edit'
    if (!node.config.resolution || String(node.config.resolution).toLowerCase() === '1k') {
      node.config.resolution = '2k'
    }
    node.data = {
      ...(node.data || {}),
      skillModelAuto: true,
      skillModelReason: model === MULTI_CAMERA_TEXT_MODEL ? 'text-fidelity' : 'portrait-consistency'
    }
  }

  const selectImageMultiGridFeature = (featureId: ImageMultiGridFeatureId) => {
    imageMultiGridFeature.value = featureId
  }

  const setImageMultiGridSetting = (
    key: 'characterRatio' | 'multiCameraMode' | 'superStoryboardResolution',
    value: string
  ) => {
    imageMultiGridSettings.value = {
      ...imageMultiGridSettings.value,
      [key]: value
    }
  }

  const runImageMultiGridFeature = async (source: CanvasNode) => {
    if (imageFeatureBusyNodeId.value || source.status === 'uploading') return
    const featureId = imageMultiGridFeature.value
    if (!featureId || !canRunImageMultiGrid.value) return
    const feature = imageMultiGridFeatures.find((item) => item.id === featureId)
    if (!feature) return

    const resolution = imageMultiGridResolution.value
    const model = imageMultiGridModel.value
    imageFeatureBusyNodeId.value = source.id
    try {
      if (!(await ensureCanvasSkillsForAction())) return
      const derived = prepareImageSkillFeature(source, featureId, feature.label, {
        model,
        resolution
      })
      if (!derived) return

      if (featureId === 'character-three-view') {
        derived.config.ratio = imageMultiGridSettings.value.characterRatio
      } else if (featureId === MULTI_CAMERA_SKILL_ID) {
        initializeSkillParameterDefaults(derived, canvasSkillMap.get(MULTI_CAMERA_SKILL_ID)!)
        derived.config.skillParameters = {
          ...derived.config.skillParameters,
          [MULTI_CAMERA_SKILL_ID]: {
            ...(derived.config.skillParameters?.[MULTI_CAMERA_SKILL_ID] || {}),
            variation: imageMultiGridSettings.value.multiCameraMode === 'custom'
              ? 'creative'
              : imageMultiGridSettings.value.multiCameraMode,
            contentPriority: 'portrait'
          }
        }
      }

      const userPrompt = featureId === 'storyboard-nine-grid'
        ? imageMultiGridSettings.value.storyboardPrompt.trim()
        : featureId === 'super-storyboard'
          ? imageMultiGridSettings.value.superStoryboardPrompt.trim()
          : featureId === 'multi-camera-nine-grid' && imageMultiGridSettings.value.multiCameraMode === 'custom'
            ? imageMultiGridSettings.value.multiCameraCustomPrompt.trim()
            : ''
      const templatePrompt = getImageMultiGridTemplatePrompt(featureId)
      const token = buildCanvasSkillToken(canvasSkillMap.get(featureId)!)
      const visiblePrompt = [token, userPrompt].filter(Boolean).join('\n')
      derived.inputs.prompt = visiblePrompt
      derived.data = {
        ...(derived.data || {}),
        promptDraft: visiblePrompt,
        // Template instructions are execution-only. Keep the Canvas editor
        // limited to the Skill chip and text entered by the user.
        skillExecutionSupplement: templatePrompt
          ? { skillId: featureId, prompt: templatePrompt }
          : undefined
      }
      activeNodePrompt.value = visiblePrompt
      promptCaretOffset.value = visiblePrompt.length

      saveCanvasState()
      scheduleRemoteSave()
      await nextTick()
      renderPromptEditor()
      await quickGenerate(derived.id)
    } finally {
      imageFeatureBusyNodeId.value = ''
    }
  }

  return {
    imageMultiGridCurrentFeature,
    imageMultiGridPreviewCellCount,
    imageMultiGridResolution,
    imageMultiGridCost,
    canRunImageMultiGrid,
    getImageMultiGridPreviewPosition,
    hasMultiCameraSkill,
    applyAutomaticMultiCameraModel,
    selectImageMultiGridFeature,
    setImageMultiGridSetting,
    runImageMultiGridFeature
  }
}
