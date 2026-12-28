import type { CanvasNode } from '../../../entities/canvas/model/types'
import { imageRuntimeModelForUiValue, modelByUiValue, type EnabledModel } from '../../../entities/generation-model/model/catalog.ts'
import type { GenerationPricingPolicy } from '../../../shared/api/models'
import { getGenerationCreditCost, getPlannerCreditCost } from '../../generation-task/model/pricing.ts'
import { storyNodeReady, storyPlannerPrompt, storyPlannerTokenLimit, type StoryProductionOptions, type StoryPlan } from './story-production.ts'

export function estimateStoryProduction(
  options: StoryProductionOptions, models: EnabledModel[], policy: GenerationPricingPolicy | null,
  plan?: StoryPlan, nodes: CanvasNode[] = []
) {
  const existing = new Map(nodes.map(node => [node.data?.storyKey, node]))
  const pending = (node?: CanvasNode) => !storyNodeReady(node) && node?.status !== 'running' && node?.status !== 'uploading'
  const planner = existing.get('plan')
  const textModel = modelByUiValue(models, planner?.config.model || options.textModel)
  const parsing = pending(planner) ? getPlannerCreditCost(textModel?.pricing_config, policy,
    String(planner?.inputs.prompt || storyPlannerPrompt(options)), Number(planner?.config.max_tokens || storyPlannerTokenLimit)) : 0

  let generation: number | null = 0
  function add(key: string, type: 'image' | 'video', references: number, ratio: string, duration?: number) {
    const node = existing.get(key)
    if (!pending(node) || generation === null) return
    const image = type === 'image'
    const config = { ratio, resolution: image ? options.imageResolution : options.videoResolution,
      duration, generate_audio: !image, ...(image ? {} : { generation_mode: 'first_frame' }), ...node?.config }
    const selected = String(node?.config.model || (image ? options.imageModel : options.videoModel))
    const runtime = image ? imageRuntimeModelForUiValue(models, selected, references > 0) : selected
    const model = modelByUiValue(models, runtime || selected)
    if (!model) { generation = null; return }
    generation += getGenerationCreditCost(type, model.code, config.resolution || '2k', config.duration, references, {
      pricingConfig: model.pricing_config, pricingPolicy: policy, params: config, inputRoles: image ? [] : ['first_frame']
    })
  }

  // Before parsing, show one explicit scenario. Once available, use each shot's own cast and duration.
  for (const character of plan?.characters ?? [{ id: 'c1' }]) {
    add('appearance:' + character.id, 'image', 0, options.ratio)
    add('views:' + character.id, 'image', 1, '16:9')
  }
  for (const scene of plan?.scenes ?? [{ id: 's1' }]) add('scene:' + scene.id, 'image', 0, options.ratio)
  const shots = plan?.shots ?? Array.from({ length: options.maxShots }, (_, i) => ({
    id: String(i), character_ids: ['c1'], duration: options.durations[0] || 5
  }))
  for (const shot of shots) {
    add('camera:' + shot.id, 'image', 0, options.ratio)
    add('frame:' + shot.id, 'image', shot.character_ids.length + 2, options.ratio)
    if (options.videos) add('video:' + shot.id, 'video', 1, options.ratio, shot.duration)
  }
  return { parsing, generation, total: parsing === null || generation === null ? null : parsing + generation }
}
