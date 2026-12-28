import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({'/shared/api/auth':'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'})
test.after(() => hooks.deregister())
const catalog = await import('../src/entities/generation-model/model/catalog.ts')
const { getSupportedVideoGenerationModes, audioReferenceVideoModels } = await import('../src/features/canvas/model/generation-catalog.ts')
const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')
for (const [code, label] of [['magi-2', 'MAGI-2'], ['magi-2-special', 'MAGI-2 特价按次']]) {
 test(`${code} catalog discovery, frames and multimodal references`, () => {
  const modes = ['text_to_video', 'image_to_video', 'reference_to_video', 'video_to_video', ...(code === 'magi-2' ? ['first_last'] : [])]
  const models: any[] = [{code, name:label, model_type:'video', capabilities:{modes, resolutions:['1080p'],ratios:['16:9','9:16'],durations:[4,5,30]}}]
  assert.equal(catalog.modelByUiValue(models, label)?.code, code)
  assert.equal(catalog.modelDisplayName(models, code), label!.replace(' 特价按次', ''))
  assert.equal(catalog.modelPickerValueForUiValue(code), label)
  const choices = getSupportedVideoGenerationModes(label!, code!, modes)
  for (const mode of ['text_to_video', 'first_frame', 'omni_reference']) assert.ok(choices.includes(mode as any))
  assert.equal(choices.includes('first_last'), code === 'magi-2')
  assert.ok(!choices.includes('video_edit') && !choices.includes('video_extend'))
  assert.ok(audioReferenceVideoModels.has(code!) && audioReferenceVideoModels.has(label!))
  // Zero is an internal wallet precheck sentinel. The view says 实时估价;
  // a missing supplier key is enforced by the real backend quote endpoint.
  assert.equal(getGenerationCreditCost('video', label!, '1080p', 5, 1, {pricingConfig:{quote_rule:{strategy:'provider_quote'}}}), 0)
  assert.equal(getGenerationCreditCost('video', label!, '1080p', 5), 0)
 })
}
