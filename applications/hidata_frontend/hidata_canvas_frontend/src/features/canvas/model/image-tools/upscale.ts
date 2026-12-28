import type { CanvasNode } from '../../../../entities/canvas/model/types'
import type { GenerationPricingPolicy } from '../../../../shared/api/models'
import { getGenerationCreditCost } from '../../../generation-task/model/pricing.ts'

export const isAiUpscaleNode = (node: CanvasNode) => node.type === 'image'
  && (node.data?.imageFeatureType === 'image-upscale-ai' || node.data?.specializedImageTool === 'upscale')

// Match the dedicated image-tool endpoint; generic image-model prices do not apply.
export const imageUpscaleCreditCost = (policy?: GenerationPricingPolicy | null) => getGenerationCreditCost(
  'image', 'wavespeed-ai/image-upscaler', '4k', undefined, 0, {
    pricingConfig: { enabled: true, currency: 'USD', quote_rule: { strategy: 'fixed', price: '0.01' },
      sale_rule: { mode: 'multiplier', multiplier: '2' } },
    pricingPolicy: policy
  }
)
