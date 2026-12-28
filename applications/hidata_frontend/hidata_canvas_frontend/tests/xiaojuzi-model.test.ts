import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({
  '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'
})
test.after(() => hooks.deregister())
const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')
const { getGenerationCreditCost: commonPrice } = await import('../../hidata_common_frontend/src/features/canvas-integration/model/pricing.ts')
const { modelByUiValue, filterModelPickerValues } = await import('../src/entities/generation-model/model/catalog.ts')
const { getSupportedVideoGenerationModes, videoModelOptions, videoModelCapabilities } = await import('../src/features/canvas/model/generation-catalog.ts')
const { createCanvasModelParameters } = await import('../src/features/canvas/model/model-parameters.ts')

const label = 'seedance2-5'
const code = 'xiaojuzi-seedance-2-5-c3'
const pricingConfig = {currency: 'CNY', quote_rule: {strategy: 'video_per_call', default_resolution: '480p',
  resolution_parameter: 'resolution', price_per_call: {'480p': '4.8', '720p': '7.8'}},
  sale_rule: {mode: 'multiplier', multiplier: '2'}}

test('canvas and common estimates charge one call at twice the C3 cost', () => {
  for (const estimate of [getGenerationCreditCost, commonPrice]) {
    for (const duration of [5, 15, 30]) {
      for (const [resolution, points] of [['480p', 480], ['720p', 780]] as const) {
        assert.equal(estimate('video', label, resolution, duration, 30, {pricingConfig, params: {max_images: 99, n: 99}}), points * 2)
      }
    }
  }
})

test('new per-call model has its own picker identity and cannot appear without backend support', () => {
  const model: any = {code, name: label, model_type: 'video', provider: {code: 'xiaojuzi'}, capabilities: {
    modes: ['text_to_video', 'reference_to_video'], resolutions: ['480p', '720p'],
    ratios: ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9'], durations: Array.from({length: 26}, (_, i) => i + 5)}}
  assert.ok(videoModelOptions.includes(label))
  assert.ok(videoModelOptions.includes('SD2.5'))
  assert.equal(modelByUiValue([model], 'SD2.5')?.code, code)
  assert.equal(modelByUiValue([model], label)?.code, code)
  assert.deepEqual(filterModelPickerValues([label], []), [])
  assert.deepEqual(filterModelPickerValues([label], [model]), [label])
  assert.deepEqual(getSupportedVideoGenerationModes(label, code, model.capabilities.modes), ['omni_reference', 'text_to_video'])
  const controls = createCanvasModelParameters({enabledModels: ref([model]), getVideoReferenceItems: () => [],
    getEffectiveVideoInputUrls: () => [], getVideoEffectiveMode: () => 'omni_reference', normalizeReferences: () => []})
  const node: any = {type: 'video', config: {model: label}, inputs: {}}
  assert.deepEqual(controls.getNodeResolutionOptions(node), ['480p', '720p'])
  assert.deepEqual(controls.getNodeDurationOptions(node), Array.from({length: 26}, (_, i) => i + 5))
})

test('seedance2.5 presents one switchable provider identity at the same per-second price', () => {
  const canonical = 'seedance2.5'
  const model: any = {code: 'jinchuan-seedance-2-5', name: canonical, model_type: 'video', provider: {code: 'jinchuan'}, capabilities: {
    modes: ['text_to_video', 'reference_to_video'], resolutions: ['480p', '720p', '1080p'], durations: Array.from({length: 27}, (_, i) => i + 4)}}
  assert.ok(videoModelOptions.includes(canonical))
  assert.deepEqual(videoModelCapabilities[canonical].resolutions, ['480p', '720p', '1080p'])
  assert.equal(modelByUiValue([model], canonical)?.code, model.code)
  const perSecondPricing = {currency: 'CNY', quote_rule: {strategy: 'video_duration', default_resolution: '480p',
    resolution_parameter: 'resolution', request_duration_field: 'duration',
    price_per_second: {'480p': '0.8', '720p': '1.2', '1080p': '1.9'}},
    sale_rule: {mode: 'multiplier', multiplier: '1'}}
  assert.equal(getGenerationCreditCost('video', canonical, '480p', 5, 30, {pricingConfig: perSecondPricing, params: {}}), 400)
  assert.equal(getGenerationCreditCost('video', canonical, '720p', 30, 30, {pricingConfig: perSecondPricing, params: {}}), 3600)
  assert.equal(getGenerationCreditCost('video', canonical, '1080p', 4, 30, {pricingConfig: perSecondPricing, params: {}}), 760)
})

test('full route exposes per-second pricing capabilities', () => {
  const fullLabel = 'seedance2-5-全参'
  const fullCode = 'xiaojuzi-seedance-2-5-full'
  const pricingConfig = {currency: 'CNY', quote_rule: {strategy: 'video_duration', default_resolution: '480p',
    resolution_parameter: 'resolution', request_duration_field: 'duration',
    price_per_second: {'480p': '0.28', '720p': '0.45', '1080p': '0.95'}},
    sale_rule: {mode: 'multiplier', multiplier: '1'}}
  assert.ok(videoModelOptions.includes(fullLabel))
  assert.equal(modelByUiValue([{code: fullCode, name: fullLabel, model_type: 'video', provider: {code: 'xiaojuzi'}}] as any, fullLabel)?.code, fullCode)
  for (const [resolution, points] of [['480p', 112], ['720p', 180], ['1080p', 380]] as const) {
    assert.equal(getGenerationCreditCost('video', fullLabel, resolution, 4, 30, {pricingConfig, params: {}}), points)
  }
})
