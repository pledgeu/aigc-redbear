import type {
  CanvasNodeType
} from '../../../entities/canvas/model/types'
import type {
  GenerationPricingPolicy
} from '../../../shared/api/models'

type PricingEstimateContext = {
  pricingConfig?: Record<string, unknown>
  params?: Record<string, unknown>
  inputRoles?: string[]
  inputVideoDuration?: number
  pricingPolicy?: GenerationPricingPolicy | null
}

const FALLBACK_POINT_VALUE_CNY = 0.01
const FALLBACK_TARGET_MARGIN_RATE = 0.50
const FALLBACK_USD_CNY_RATE = 7.20

const imageCreditPrices: Record<
  string,
  Record<string, number>
> = {
  seedream5_pro: { '1k': 60, '2k': 120 },
  seedream5_lite: { '1k': 30, '2k': 50, '4k': 90 },
  nano_banana: { '1k': 60, '2k': 60, '4k': 60 },
  nano_banana_edit: { '1k': 60, '2k': 60, '4k': 60 },
  nano_banana_21: { '1k': 72, '2k': 108, '4k': 243 },
  muse_image: { '1k': 20, '2k': 20, '4k': 20 },
  nano_banana_2: { '1k': 90, '2k': 130, '4k': 180 },
  nano_banana_2_edit: { '1k': 90, '2k': 130, '4k': 180 },
  nano_banana_pro: { '1k': 150, '2k': 180, '4k': 240 },
  nano_banana_pro_edit: { '1k': 150, '2k': 180, '4k': 240 },
  // Medium-quality prices from the current WaveSpeed model catalog. GPT
  // image edits include one reference; extra references are billed below.
  gpt_image_2: { '1k': 60, '2k': 100, '4k': 180 },
  gpt_image_2_edit: { '1k': 70, '2k': 110, '4k': 190 },
  gpt_image_2_5: { '1k': 34, '2k': 56, '4k': 98 },
  gpt_image_2_5_edit: { '1k': 55, '2k': 77, '4k': 119 },
  grok_2_image: { '1k': 70, '2k': 70, '4k': 70 },
  grok_image: { '1k': 20, '2k': 20, '4k': 20 },
  grok_image_quality: { '1k': 50, '2k': 70, '4k': 70 },
  kling_image_3_0: { '1k': 60, '2k': 90, '4k': 90 }
}

const videoCreditPrices: Record<
  string,
  Record<string, number>
> = {
  seedance2_0: { '480p': 70, '720p': 140, '1080p': 350 },
  seedance2_0_fast: { '480p': 60, '720p': 120 },
  seedance2_0_mini: { '480p': 45, '720p': 80 },
  moma_seedance2_0: {
    '480p': 70,
    '720p': 140,
    '1080p': 350
  },
  kling3_0: { '720p': 90, '1080p': 120, '4k': 200 },
  grok_video: { '480p': 50, '720p': 70 },
  happyhorse_1_1_t2v: {
    '480p': 130,
    '720p': 130,
    '1080p': 180
  },
  happyhorse_1_1_i2v: {
    '480p': 130,
    '720p': 130,
    '1080p': 180
  },
  happyhorse_1_1_r2v: {
    '480p': 130,
    '720p': 130,
    '1080p': 180
  },
  happyhorse_t2v: {
    '480p': 130,
    '720p': 130,
    '1080p': 180
  },
  happyhorse_i2v: {
    '480p': 130,
    '720p': 130,
    '1080p': 180
  },
  happyhorse_r2v: {
    '480p': 130,
    '720p': 130,
    '1080p': 180
  }
}

const videoInputCreditPrices: Record<string, Record<string, number>> = {
  seedance2_0: { '480p': 80, '720p': 170, '1080p': 420 },
  seedance2_0_fast: { '480p': 65, '720p': 135 },
  seedance2_0_mini: { '480p': 50, '720p': 90 },
  moma_seedance2_0: { '480p': 80, '720p': 170, '1080p': 420 }
}

const hasVideoInput = (roles: string[] = []) => roles.some(
  (role) => role === 'input_video' || role === 'reference_video'
)

const normalizeImageModel = (model: string) => {
  const value = model
    .trim()
    .toLowerCase()
    .replace(/[-_]/g, ' ')
    .replace(/\s+/g, ' ')
  const isEdit = value.includes('edit')
  if (value.includes('seedream') && value.includes('pro')) return 'seedream5_pro'
  if (value.includes('seedream')) return 'seedream5_lite'
  if (value.includes('muse image')) return 'muse_image'
  if (/nano banana 2[ .]1/.test(value)) return 'nano_banana_21'
  if (value.includes('nano banana')) {
    if (value.includes('2')) {
      return isEdit
        ? 'nano_banana_2_edit'
        : 'nano_banana_2'
    }
    if (value.includes('pro')) {
      return isEdit
        ? 'nano_banana_pro_edit'
        : 'nano_banana_pro'
    }
    return isEdit ? 'nano_banana_edit' : 'nano_banana'
  }
  if (
    /^(?:gpt )?image ?2[ .][56](?:$| )/.test(value)
  ) {
    return isEdit ? 'gpt_image_2_5_edit' : 'gpt_image_2_5'
  }
  if (
    value.includes('gpt image 2')
    || value === 'image2'
    || value === 'image 2'
  ) {
    return isEdit ? 'gpt_image_2_edit' : 'gpt_image_2'
  }
  if (
    value.includes('grok 2 image')
    || value.includes('gork 2 image')
  ) return 'grok_2_image'
  if (value.includes('grok') && value.includes('image')) {
    return value.includes('quality')
      ? 'grok_image_quality'
      : 'grok_image'
  }
  if (
    (
      value.includes('kling')
      && value.includes('image')
    )
    || value.includes('可灵图片')
  ) return 'kling_image_3_0'
  return value.replace(/\s+/g, '_')
}

const normalizeImageQuality = (quality: string) => {
  const value = quality.trim().toLowerCase()
  if (
    value === '1k'
    || value === '2k'
    || value === '4k'
  ) return value
  if (value.includes('1')) return '1k'
  if (value.includes('4')) return '4k'
  return '2k'
}

const normalizeVideoModel = (model: string) => {
  const value = model
    .trim()
    .toLowerCase()
    .replace(/[-_]/g, ' ')
    .replace(/\s+/g, ' ')
  if (
    (
      value.includes('moma')
      || value.includes('移动云')
    )
    && value.includes('seedance')
  ) return 'moma_seedance2_0'
  if (
    value.includes('kling')
    || value.includes('可灵')
  ) return 'kling3_0'
  if (
    value.includes('grok')
    && value.includes('video')
  ) return 'grok_video'
  if (
    value.includes('seedance')
    && value.includes('mini')
  ) return 'seedance2_0_mini'
  if (
    value.includes('seedance')
    && value.includes('fast')
  ) return 'seedance2_0_fast'
  if (value.includes('seedance')) return 'seedance2_0'
  if (value.includes('happyhorse')) {
    const prefix = (
      value.includes('1 1')
      || model.toLowerCase().includes('1.1')
    )
      ? 'happyhorse_1_1'
      : 'happyhorse'
    if (value.includes('r2v')) return `${prefix}_r2v`
    if (value.includes('i2v')) return `${prefix}_i2v`
    return `${prefix}_t2v`
  }
  return value.replace(/\s+/g, '_')
}

const normalizeVideoResolution = (
  resolution: string
) => {
  const value = resolution.trim().toLowerCase()
  if (
    value.includes('4k')
    || value.includes('2160')
  ) return '4k'
  if (value.includes('1080')) return '1080p'
  if (value.includes('480')) return '480p'
  return '720p'
}

const normalizeDuration = (
  duration: number | string | undefined
) => {
  const value = Number(duration ?? 5)
  return Number.isFinite(value)
    ? Math.max(1, Math.floor(value))
    : 5
}

const nonNegativeNumber = (
  value: unknown
): number | null => {
  if (typeof value === 'boolean') return null
  const numberValue = Number(value)
  if (!Number.isFinite(numberValue) || numberValue < 0) return null
  return numberValue
}

const readNestedValue = (
  source: Record<string, unknown>,
  path: string
): unknown => {
  let value: unknown = source
  for (const segment of path.split('.')) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return undefined
    value = (value as Record<string, unknown>)[segment]
  }
  return value
}

const normalizeParameterValue = (value: unknown) => {
  if (typeof value === 'boolean') return value ? 'true' : 'false'
  if (value == null) return 'null'
  return String(value).trim().toLowerCase()
}

const configuredRequestCharge = (
  mapping: unknown,
  params: Record<string, unknown>
) => {
  if (!mapping || typeof mapping !== 'object' || Array.isArray(mapping)) return 0
  return Object.entries(mapping as Record<string, unknown>).reduce((total, [path, prices]) => {
    if (!prices || typeof prices !== 'object' || Array.isArray(prices)) return total
    const key = normalizeParameterValue(readNestedValue(params, path))
    return total + (nonNegativeNumber((prices as Record<string, unknown>)[key]) ?? 0)
  }, 0)
}

const configuredMultipliers = (
  rule: Record<string, unknown>,
  params: Record<string, unknown>,
  inputRoles: string[]
) => {
  const values: number[] = []
  const roleMapping = rule.input_role_multipliers
  if (roleMapping && typeof roleMapping === 'object' && !Array.isArray(roleMapping)) {
    for (const role of new Set(inputRoles)) {
      const value = nonNegativeNumber((roleMapping as Record<string, unknown>)[role])
      if (value != null && value > 0) values.push(value)
    }
  }
  const parameterMapping = rule.request_parameter_multipliers
  if (parameterMapping && typeof parameterMapping === 'object' && !Array.isArray(parameterMapping)) {
    for (const [path, multipliers] of Object.entries(parameterMapping as Record<string, unknown>)) {
      if (!multipliers || typeof multipliers !== 'object' || Array.isArray(multipliers)) continue
      const key = normalizeParameterValue(readNestedValue(params, path))
      const value = nonNegativeNumber((multipliers as Record<string, unknown>)[key])
      if (value != null && value > 0) values.push(value)
    }
  }
  if (!values.length) return 1
  return rule.multiplier_mode === 'maximum'
    ? Math.max(...values)
    : values.reduce((result, value) => result * value, 1)
}

const configuredProviderCost = (
  nodeType: CanvasNodeType,
  qualityOrResolution: string,
  duration: number | string | undefined,
  referenceCount: number,
  context: PricingEstimateContext
): number | null => {
  const config = context.pricingConfig
  if (!config || typeof config !== 'object' || Array.isArray(config)) return null
  const ruleValue = config.quote_rule
  if (!ruleValue || typeof ruleValue !== 'object' || Array.isArray(ruleValue)) return null
  const rule = ruleValue as Record<string, unknown>
  const params = {
    ...(context.params || {}),
    resolution: qualityOrResolution,
    size: qualityOrResolution,
    duration: duration ?? context.params?.duration
  }

  if (rule.strategy === 'fixed') return nonNegativeNumber(rule.price)

  if (nodeType === 'video' && rule.strategy === 'video_per_call') {
    const prices = rule.price_per_call as Record<string, unknown> | undefined
    const field = typeof rule.resolution_parameter === 'string' ? rule.resolution_parameter : 'resolution'
    const resolution = String(readNestedValue(params, field) || qualityOrResolution || rule.default_resolution || '')
    return nonNegativeNumber(prices?.[resolution])
  }

  if (nodeType === 'image' && rule.strategy === 'image') {
    const matrix = rule.price_matrix
    if (!matrix || typeof matrix !== 'object' || Array.isArray(matrix)) return null
    const rowParameter = typeof rule.row_parameter === 'string' ? rule.row_parameter : ''
    const columnParameter = typeof rule.column_parameter === 'string' ? rule.column_parameter : ''
    const row = rowParameter
      ? String(readNestedValue(params, rowParameter) ?? rule.default_row ?? 'default')
      : String(rule.default_row ?? 'default')
    const column = columnParameter
      ? String(readNestedValue(params, columnParameter) ?? rule.default_column ?? 'default')
      : String(rule.default_column ?? 'default')
    const rowPrices = (matrix as Record<string, unknown>)[row]
    if (!rowPrices || typeof rowPrices !== 'object' || Array.isArray(rowPrices)) return null
    const unitPrice = nonNegativeNumber((rowPrices as Record<string, unknown>)[column])
    if (unitPrice == null) return null
    const includedInputs = nonNegativeNumber(rule.included_input_count) ?? 0
    const additionalInputPrice = nonNegativeNumber(rule.additional_input_price) ?? 0
    const countField = typeof rule.request_count_field === 'string'
      ? rule.request_count_field
      : 'max_images'
    const count = nonNegativeNumber(readNestedValue(params, countField)) ?? 1
    return unitPrice * count
      + Math.max(0, referenceCount - includedInputs) * additionalInputPrice
      + configuredRequestCharge(rule.request_parameter_surcharges, params)
  }

  if (nodeType === 'video' && rule.strategy === 'video_duration') {
    const prices = rule.price_per_second
    if (!prices || typeof prices !== 'object' || Array.isArray(prices)) return null
    const resolution = String(
      rule.resolution_parameter === ''
        ? rule.default_resolution
        : readNestedValue(params, String(rule.resolution_parameter || 'resolution'))
          ?? rule.default_resolution
          ?? qualityOrResolution
    )
    const priceMap = prices as Record<string, unknown>
    const price = hasVideoInput(context.inputRoles)
      ? priceMap[`${resolution}_with_video_input`] ?? priceMap[resolution]
      : priceMap[resolution]
    const unitPrice = nonNegativeNumber(price)
    if (unitPrice == null) return null
    const outputDuration = rule.bill_output_duration === false
      ? 0
      : normalizeDuration(duration)
    let inputDuration = rule.bill_input_duration === true
      ? Math.max(0, Number(context.inputVideoDuration || 0))
      : 0
    if (rule.bill_input_duration === true && rule.minimum_input_duration_matches_output === true && hasVideoInput(context.inputRoles)) {
      inputDuration = Math.max(inputDuration, outputDuration)
    }
    const includedImages = nonNegativeNumber(rule.included_input_image_count) ?? 0
    const additionalImagePrice = nonNegativeNumber(rule.additional_input_image_price) ?? 0
    const imageInputs = context.inputRoles?.filter((role) => (
      role === 'reference_image' || role === 'first_frame' || role === 'last_frame'
    )).length ?? referenceCount
    const inputPrices = rule.input_price_per_second as Record<string, unknown> | undefined
    const inputUnitPrice = nonNegativeNumber(inputPrices?.[resolution]) ?? unitPrice
    return (inputDuration * inputUnitPrice + outputDuration * unitPrice)
      * configuredMultipliers(rule, params, context.inputRoles || [])
      + Math.max(0, imageInputs - includedImages) * additionalImagePrice
      + configuredRequestCharge(rule.request_parameter_surcharges, params)
  }

  return null
}

const configuredCreditCost = (
  providerCost: number | null,
  pricingConfig?: Record<string, unknown>,
  pricingPolicy?: GenerationPricingPolicy | null,
  outputCount = 1,
  referenceCount = 0,
  requestedSeconds = 1
) => {
  if (providerCost == null) return null
  const usdCnyRate = nonNegativeNumber(pricingPolicy?.usd_cny_rate)
    ?? FALLBACK_USD_CNY_RATE
  const targetMarginRate = nonNegativeNumber(pricingPolicy?.target_margin_rate)
    ?? FALLBACK_TARGET_MARGIN_RATE
  const pointValueCny = nonNegativeNumber(pricingPolicy?.point_value_cny)
    ?? FALLBACK_POINT_VALUE_CNY
  const minimumChargePoints = Math.max(
    0,
    Math.floor(nonNegativeNumber(pricingPolicy?.minimum_charge_points) ?? 1)
  )
  let providerCostCny = pricingConfig?.currency === 'USD'
    ? providerCost * usdCnyRate
    : providerCost
  const imageRule = pricingConfig?.quote_rule as Record<string, unknown> | undefined
  const referencePoints = imageRule?.strategy === 'image' && imageRule.additional_input_points != null
    ? nonNegativeNumber(imageRule.additional_input_points)
    : null
  let referenceSaleCny = 0
  if (referencePoints != null) {
    const extraInputs = Math.max(0, referenceCount - (nonNegativeNumber(imageRule?.included_input_count) ?? 0))
    const referenceCost = extraInputs * (nonNegativeNumber(imageRule?.additional_input_price) ?? 0)
    providerCostCny = Math.max(0, providerCostCny - referenceCost * (pricingConfig?.currency === 'USD' ? usdCnyRate : 1))
    referenceSaleCny = extraInputs * referencePoints * pointValueCny
  }
  const saleRule = pricingConfig?.sale_rule as { mode?: string; multiplier?: string; unit_price_cny?: string; billing_unit?: string } | undefined
  const saleAmount = (saleRule?.mode === 'fixed'
    ? Number(saleRule.unit_price_cny) * (saleRule.billing_unit === 'second' ? requestedSeconds : outputCount)
    : saleRule?.mode === 'multiplier'
      ? providerCostCny * Number(saleRule.multiplier)
      : providerCostCny / (1 - targetMarginRate)) + referenceSaleCny
  if (!Number.isFinite(saleAmount)) return null
  if (saleAmount <= 0) return 0
  return Math.max(minimumChargePoints, Math.ceil(Number((saleAmount / pointValueCny).toFixed(8))))
}

export function getPlannerCreditCost(config: Record<string, unknown> | undefined, policy: GenerationPricingPolicy | null,
  prompt: string, outputTokens: number): number | null {
  const rule = config?.quote_rule as Record<string, unknown> | undefined
  if (!rule) return null
  const characters = Array.from(prompt).length
  let cost: number
  switch (rule.strategy) {
    case 'token':
      cost = (characters * Number(rule.quote_input_tokens_per_character ?? 1) * Number(rule.input_per_million)
        + outputTokens * Number(rule.quote_output_tokens_multiplier ?? 1) * Number(rule.output_per_million)) / 1_000_000
      break
    case 'character':
      cost = characters / Number(rule.unit_characters ?? 10000) * Number(rule.price_per_unit)
      break
    case 'fixed':
      cost = Number(rule.price)
      break
    default:
      return null
  }
  return Number.isFinite(cost) && cost >= 0 ? configuredCreditCost(cost, {
    currency: config?.currency, sale_rule: { mode: 'multiplier', multiplier: '2' }
  }, policy) : null
}

export const getCreditsForProviderCost = (
  providerCost: number,
  currency: 'CNY' | 'USD' = 'CNY',
  pricingPolicy?: GenerationPricingPolicy | null
) => configuredCreditCost(
  providerCost,
  { currency },
  pricingPolicy
) ?? 0

export const getGenerationCreditCost = (
  nodeType: CanvasNodeType,
  model: string,
  qualityOrResolution: string,
  duration?: number | string,
  referenceCount = 0,
  context: PricingEstimateContext = {}
) => {
  if (/^(?:suno-music|(?:Hi )?Suno 音乐)$/i.test(model.trim())) {
    const sale = context.pricingConfig?.sale_rule as { mode?: string } | undefined
    return sale?.mode === 'fixed'
      ? configuredCreditCost(0, context.pricingConfig, context.pricingPolicy, 1) ?? 0
      : 0
  }
  // A live supplier estimate has no meaningful local fallback. The backend
  // obtains the exact material-aware quote and enforces the wallet balance.
  if (model.startsWith('token6688-') || model.endsWith('（AI工坊）') || /^magi-2(?:-special| 特价按次)?$/i.test(model.trim())
    || (context.pricingConfig?.quote_rule as Record<string, unknown> | undefined)?.strategy === 'provider_quote') return 0
  const configuredCost = configuredCreditCost(
    configuredProviderCost(
      nodeType,
      qualityOrResolution,
      duration,
      referenceCount,
      context
    ),
    context.pricingConfig,
    context.pricingPolicy,
    nodeType === 'image' ? Math.max(1, Number(readNestedValue(context.params || {}, String((context.pricingConfig?.quote_rule as Record<string, unknown> | undefined)?.request_count_field || 'max_images')) || context.params?.n || 1)) : 1,
    referenceCount,
    nodeType === 'video' ? normalizeDuration(duration) : 1
  )
  const stickerPoints = nodeType === 'image' && context.params?.output_format === 'gif'
    && /^(?:Image2\.6(?: edit)?|gpt-image-2-6-(?:text-to-image|image-edit))$/i.test(model) ? 40 : 0
  if (configuredCost != null) return configuredCost + stickerPoints

  if (nodeType === 'video') {
    if (/^(?:kling|可灵)[ -]?4(?:[.-]0)?$/i.test(model.trim())) {
      // Official preview costs; avoid falling back to the older Kling tariff.
      const withVideo = hasVideoInput(context.inputRoles)
      const hd = normalizeVideoResolution(qualityOrResolution) === '1080p'
      const unitCost = withVideo ? (hd ? 1.0152 : 0.6768) : (hd ? 1.692 : 1.1304)
      const output = normalizeDuration(duration)
      const billable = output + (withVideo ? Math.max(output, Number(context.inputVideoDuration || 0)) : 0)
      return getCreditsForProviderCost(unitCost * billable, 'CNY', context.pricingPolicy)
    }
    const modelKey = normalizeVideoModel(model)
    const resolutionKey = normalizeVideoResolution(
      qualityOrResolution
    )
    const prices = hasVideoInput(context.inputRoles)
      ? videoInputCreditPrices[modelKey] ?? videoCreditPrices[modelKey]
      : videoCreditPrices[modelKey]
    const pricePerSecond = (
      prices?.[resolutionKey]
      ?? 130
    )
    return pricePerSecond * normalizeDuration(duration)
  }
  if (nodeType === 'music') return 5
  if (nodeType === 'text') return 1
  if (nodeType !== 'image') return 0
  const modelKey = normalizeImageModel(model)
  const qualityKey = normalizeImageQuality(
    qualityOrResolution
  )
  const baseCost = imageCreditPrices[modelKey]?.[qualityKey] ?? 30
  const additionalReferenceCost = modelKey === 'nano_banana_21'
    ? Math.ceil(Math.max(0, Math.floor(referenceCount)) * 3.6)
    : modelKey === 'gpt_image_2_edit'
    ? Math.max(0, Math.floor(referenceCount) - 1) * 12
    : modelKey === 'gpt_image_2_5_edit'
      ? Math.max(0, Math.floor(referenceCount) - 1) * 11
    : modelKey === 'seedream5_pro'
      ? Math.max(0, Math.floor(referenceCount) - 1) * 4
      : 0
  return baseCost + additionalReferenceCost + stickerPoints
}
