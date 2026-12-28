import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({
  '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'
})
test.after(() => hooks.deregister())
const catalog = await import('../src/entities/generation-model/model/catalog.ts')
const { audioReferenceVideoModels } = await import('../src/features/canvas/model/generation-catalog.ts')
const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')

test('A1 remains distinct from both old Seedance routes and sells at 80 points/second', () => {
  const code = 'xiaojuzi-seedance-2-5-480p-a1'
  const models: any[] = [
    { code, name: 'seedance2--5', model_type: 'video', capabilities: { resolutions:['480p'], durations:[4,5,30], max_reference_videos:0 } },
    { code:'xiaojuzi-seedance-2-5-c3', name:'SD2.5', model_type:'video', capabilities:{} },
    { code:'xiaojuzi-seedance-2-5-full', name:'seedance2.5', model_type:'video', capabilities:{} }
  ]
  assert.equal(catalog.modelByUiValue(models,'seedance2--5')?.code,code)
  assert.equal(catalog.modelPickerValueForUiValue(code),'seedance2--5')
  assert.equal(catalog.modelDisplayName(models,code),'seedance2--5')
  assert.equal(catalog.isModelVisible(models[0]),true)
  assert.ok(audioReferenceVideoModels.has(code))
  assert.ok(audioReferenceVideoModels.has('seedance2--5'))
  assert.deepEqual(catalog.uniqueModelPickerValues([code,'SD2.5','seedance2.5'],models),['seedance2--5','SD2.5','seedance2.5'])
  assert.notEqual(catalog.modelCodeForUiValue('seedance2-5'),code)
  const pricingConfig = {currency:'CNY',quote_rule:{strategy:'video_duration',price_per_second:{'480p':'0.32'},default_resolution:'480p'},sale_rule:{mode:'fixed',unit_price_cny:'0.8',billing_unit:'second'}}
  for (const seconds of [4,5,15,30]) {
    assert.equal(getGenerationCreditCost('video','seedance2--5','480p',seconds,30,{pricingConfig}),80*seconds)
  }
})
