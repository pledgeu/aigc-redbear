import assert from 'node:assert/strict'
import test from 'node:test'
import {ref} from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks=registerSourceHooks({'/shared/api/auth':'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'})
test.after(()=>hooks.deregister())
const catalog=await import('../src/entities/generation-model/model/catalog.ts')
const {getGenerationCreditCost}=await import('../src/features/generation-task/model/pricing.ts')
const {createCanvasModelParameters}=await import('../src/features/canvas/model/model-parameters.ts')
const {audioReferenceVideoModels}=await import('../src/features/canvas/model/generation-catalog.ts')
test('stable backup keeps exact label and cost times two at every tier',()=>{
 const code='xiaojuzi-seedance-2-5-stable',label='seedance2.5（备用）'
 const models:any[]=[{code,name:label,model_type:'video',capabilities:{resolutions:['480p','720p','1080p','4k'],ratios:['16:9','9:16','1:1'],durations:[4,5,30]}}]
 assert.equal(catalog.modelByUiValue(models,label)?.code,code)
 assert.equal(catalog.modelDisplayName(models,code),label)
 assert.equal(catalog.modelPickerValueForUiValue(code),label)
 assert.ok(audioReferenceVideoModels.has(code));assert.ok(audioReferenceVideoModels.has(label))
 assert.notEqual(catalog.modelCodeForUiValue('seedance2.5'),code)
 assert.notEqual(catalog.modelCodeForUiValue('seedance2--5'),code)
 const config={currency:'CNY',quote_rule:{strategy:'video_duration',price_per_second:{'480p':'0.33','720p':'0.38','1080p':'1.7','4k':'2.2'},default_resolution:'720p'},sale_rule:{mode:'multiplier',multiplier:'2'}}
 for(const [resolution,rate] of [['480p',66],['720p',76],['1080p',340],['4k',440]] as const){
  for(const duration of [4,5,30])assert.equal(getGenerationCreditCost('video',label,resolution,duration,30,{pricingConfig:config}),rate*duration)
 }
})

test('stable video parameter controls retain the server 4K tier',()=>{
 const code='xiaojuzi-seedance-2-5-stable'
 const controls=createCanvasModelParameters({enabledModels:ref<any[]>([{code,capabilities:{resolutions:['480p','720p','1080p','4k']}}]),getVideoReferenceItems:()=>[],getEffectiveVideoInputUrls:()=>[],getVideoEffectiveMode:()=> 'text_to_video',normalizeReferences:()=>[]})
 const node:any={type:'video',config:{model:'seedance2.5（备用）',resolution:'4k'},inputs:{}}
 assert.deepEqual(controls.getNodeResolutionOptions(node),['480p','720p','1080p','4k'])
 controls.ensureCompatibleNodeResolution(node)
 assert.equal(node.config.resolution,'4k')
})
