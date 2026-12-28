import assert from 'node:assert/strict'
import test from 'node:test'
import fs from 'node:fs'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
import { videoParameterChoices } from '@hidata/frontend-sdk/video-parameters'
const hooks=registerSourceHooks({'/shared/api/auth':'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'})
test.after(()=>hooks.deregister())
const {createCanvasModelParameters}=await import('../src/features/canvas/model/model-parameters.ts')
const {getSupportedVideoGenerationModes}=await import('../src/features/canvas/model/generation-catalog.ts')
const models=JSON.parse(fs.readFileSync(new URL('./fixtures/token6688-stable-video.json',import.meta.url),'utf8'))
const find=(suffix:string)=>models.find((m:any)=>m.code==='token6688-stable-'+suffix)
for(const m of models) test(`${m.name}: fixed vendor quality controls channel options`,()=>{
 const mode=m.capabilities.modes.includes('text_to_video')?'text_to_video':'omni_reference'
 const choices=videoParameterChoices(m.capabilities.video_parameter_rules,{mode,...m.default_params,images:mode==='text_to_video'?0:1,videos:0,audios:0})!
 assert.ok(choices.resolutions.includes('720p'))
 assert.ok(choices.durations.includes(m.default_params.duration))
 assert.equal(choices.resolutions.includes('480p'),m.capabilities.resolutions.includes('480p'))
 const modes=getSupportedVideoGenerationModes(m.name,m.code,m.capabilities.modes)
 assert.equal(modes.includes('video_edit'),m.capabilities.modes.includes('video_edit'))
 assert.equal(modes.includes('first_last'),m.capabilities.modes.includes('first_last'))
})
test('selected 2.5 Flash stays at 720p and rejects video references',()=>{
 const rules=find('seedance-2-5-special-flash').capabilities.video_parameter_rules
 assert.deepEqual(videoParameterChoices(rules,{mode:'omni_reference',resolution:'720p',duration:30,images:1,videos:0,audios:0})!.resolutions,['720p'])
 assert.deepEqual(videoParameterChoices(rules,{mode:'omni_reference',resolution:'720p',duration:30,images:1,videos:1,audios:0})!.resolutions,[])
})
test('15 second variants cannot inherit five seconds from a prior model',()=>{
 const controls=createCanvasModelParameters({enabledModels:ref(models),getVideoReferenceItems:()=>[],getEffectiveVideoInputUrls:()=>[],getVideoEffectiveMode:()=> 'text_to_video',normalizeReferences:()=>[]})
 const node:any={type:'video',config:{model:find('seedance-2-0-special-mini').code,duration:5,resolution:'1080p',ratio:'1:1'},inputs:{}}
 controls.ensureCompatibleNodeResolution(node)
 assert.equal(node.config.duration,15);assert.equal(node.config.resolution,'720p');assert.ok(['9:16','16:9'].includes(node.config.ratio))
})
test('official edit duration is visibly derived from the source video',()=>{
 const controls=createCanvasModelParameters({enabledModels:ref(models),getVideoReferenceItems:()=>[{}],getEffectiveVideoInputUrls:()=>['https://example.com/ref.mp4'],getVideoEffectiveMode:()=> 'video_edit',normalizeReferences:()=>[]})
 const node:any={type:'video',config:{model:find('seedance-2-0').code,generation_mode:'video_edit',duration:5},inputs:{}}
 assert.match(controls.getNodeVideoParameterConstraint(node,'duration')!.valueLabel,/参考视频/)
 controls.ensureCompatibleNodeDuration(node);assert.equal(node.config.duration,null)
 assert.ok(controls.getNodeResolutionOptions(node).includes('720p'))
 assert.ok(controls.getNodeRatioOptions(node).includes('16:9'))
})

for (const suffix of ['', '-fast', '-mini']) test(`official${suffix} edit keeps valid parameter choices`, () => {
 const model = find('seedance-2-0' + suffix)
 const choices = videoParameterChoices(model.capabilities.video_parameter_rules, {
  mode: 'video_edit', resolution: '720p', ratio: '16:9', images: 1, videos: 1, audios: 0, videoSeconds: 5
 })!
 assert.ok(choices.resolutions.includes('720p'))
 assert.ok(choices.ratios.includes('16:9'))
 assert.ok(choices.limits.images >= 1)
 assert.ok(choices.limits.videos >= 1)
})
