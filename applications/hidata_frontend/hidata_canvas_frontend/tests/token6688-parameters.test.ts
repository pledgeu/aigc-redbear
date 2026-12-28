import assert from 'node:assert/strict'
import test from 'node:test'
import fs from 'node:fs'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({'/shared/api/auth':'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'})
test.after(() => hooks.deregister())
const { createCanvasModelParameters } = await import('../src/features/canvas/model/model-parameters.ts')
const models = JSON.parse(fs.readFileSync(new URL('./fixtures/token6688-video.json', import.meta.url), 'utf8'))
const options = createCanvasModelParameters({enabledModels: ref(models),getVideoReferenceItems:()=>[],getEffectiveVideoInputUrls:()=>[],getVideoEffectiveMode:node=>String(node.config.generation_mode || 'text_to_video'),normalizeReferences:()=>[]})
for (const resolution of ['540p', '720p', '1080p', '2k', '4k']) test(`Vidu ${resolution} remains selected through canvas normalization`, () => {
 const node:any={type:'video',config:{model:'token6688-viduq4',resolution,generation_mode:'first_frame'},inputs:{}}
 assert.ok(options.getNodeResolutionOptions(node).includes(resolution))
 options.ensureCompatibleNodeResolution(node)
 assert.equal(node.config.resolution,resolution)
})
test('MU extension only offers its fixed 20 second output', () => {
 const node:any={type:'video',config:{model:'token6688-mu-video',duration:10,generation_mode:'video_extend'},inputs:{}}
 assert.deepEqual(options.getNodeDurationOptions(node),[20])
 options.ensureCompatibleNodeDuration(node)
 assert.equal(node.config.duration,20)
})
test('MU director durations and ratios exclude unsupported combinations', () => {
 const node:any={type:'video',config:{model:'token6688-mu-video',duration:40,ratio:'4:3',generation_mode:'director'},inputs:{}}
 assert.deepEqual(options.getNodeDurationOptions(node),[10,20,30,60])
 assert.deepEqual(options.getNodeRatioOptions(node),['16:9','9:16','1:1'])
 options.ensureCompatibleNodeDuration(node)
 options.ensureCompatibleNodeRatio(node)
 assert.equal(node.config.duration,10)
 assert.equal(node.config.ratio,'16:9')
})
for (const model of ['token6688-viduq4','token6688-seedance-2-5-promo']) test(`${model} first frame follows the image aspect`,()=>{
 const node:any={type:'video',config:{model,generation_mode:'first_frame',ratio:'9:16'},inputs:{}}
 assert.deepEqual(options.getNodeRatioOptions(node),[])
 assert.match(options.getNodeVideoParameterConstraint(node,'ratio')?.valueLabel || '', /首帧/)
 options.ensureCompatibleNodeRatio(node)
 assert.equal(node.config.ratio,'')
})
test('MU cinematic ratios are only offered for 10 second text or reference generation',()=>{
 const node:any={type:'video',config:{model:'token6688-mu-video',duration:20,generation_mode:'text_to_video'},inputs:{}}
 assert.ok(!options.getNodeRatioOptions(node).includes('3:2'))
 node.config.duration=10
 assert.ok(options.getNodeRatioOptions(node).includes('3:2'))
 node.config.generation_mode='first_frame'
 assert.ok(!options.getNodeRatioOptions(node).includes('3:2'))
})

for (const references of [{ images: 1, videos: 1 }, { images: 11, videos: 0 }]) test(`Seedance per-call hides Flash when references exceed its lane limits ${JSON.stringify(references)}`, () => {
 const parameters = createCanvasModelParameters({enabledModels: ref(models),
  getVideoReferenceItems:()=>Array(references.images).fill({url:'https://example.com/ref.png'}),
  getEffectiveVideoInputUrls:()=>Array(references.videos).fill('https://example.com/ref.mp4'),
  getVideoEffectiveMode:()=> 'omni_reference',normalizeReferences:()=>[]})
 const node:any={type:'video',config:{model:'token6688-seedance-2-5-special',resolution:'480p',duration:5,generation_mode:'omni_reference'},inputs:{}}
 assert.deepEqual(parameters.getNodeResolutionOptions(node),['720p'])
 parameters.ensureCompatibleNodeResolution(node)
 parameters.ensureCompatibleNodeDuration(node)
 assert.equal(node.config.resolution,'720p')
 assert.equal(node.config.duration,30)
})

test('switching provider clears incompatible dimensions and hidden provider options', () => {
 const node:any={type:'video',config:{model:'token6688-seedance-2-5-special',resolution:'4k',duration:3,ratio:'2:3',generation_mode:'omni_reference',provider_options:{quality:'flash',mode:'director',video_type:'base'}},inputs:{provider_options:{style_preset:'2d_anime'}}}
 options.ensureCompatibleNodeResolution(node)
 assert.equal(node.config.resolution,'720p')
 assert.equal(node.config.duration,30)
 assert.equal(node.config.ratio,'16:9')
 assert.deepEqual(node.config.provider_options,{})
 assert.deepEqual(node.inputs.provider_options,{})
})

test('provider switching respects a 480p-only catalog without retaining the previous 1080p', () => {
 const controls=createCanvasModelParameters({enabledModels:ref<any[]>([{code:'only-480p',capabilities:{resolutions:['480p'],durations:[5,10],ratios:['16:9','9:16']}}]),getVideoReferenceItems:()=>[],getEffectiveVideoInputUrls:()=>[],getVideoEffectiveMode:()=> 'text_to_video',normalizeReferences:()=>[]})
 const node:any={type:'video',config:{model:'only-480p',resolution:'1080p',duration:30,ratio:'1:1'},inputs:{}}
 controls.ensureCompatibleNodeResolution(node);controls.ensureCompatibleNodeDuration(node);controls.ensureCompatibleNodeRatio(node)
 assert.deepEqual(controls.getNodeResolutionOptions(node),['480p'])
 assert.equal(node.config.resolution,'480p');assert.equal(node.config.duration,5);assert.equal(node.config.ratio,'16:9')
})

for (const [model,seconds,minimum,maximum] of [['token6688-kling-v4',12,12,30],['token6688-wan-3-0',15,4,15]] as const) test(`${model} combines reference length with the output duration limits`,()=>{
 const controls=createCanvasModelParameters({enabledModels:ref(models),getVideoReferenceItems:()=>[{}],getEffectiveVideoInputUrls:()=>['https://example.com/ref.mp4'],getVideoEffectiveMode:()=> 'omni_reference',normalizeReferences:()=>[],getReferenceMediaDurations:(_,kind)=>kind==='video'?[seconds]:[]})
 const node:any={type:'video',config:{model,resolution:'720p',duration:5,generation_mode:'omni_reference'},inputs:{}}
 const durations=controls.getNodeDurationOptions(node)
 assert.equal(Math.min(...durations),minimum);assert.equal(Math.max(...durations),maximum)
})

test('MU style preset narrows ratios to the supporting ORB channel',()=>{
 const node:any={type:'video',config:{model:'token6688-mu-video',resolution:'720p',duration:10,ratio:'3:2',generation_mode:'text_to_video',provider_options:{style_preset:'cinematic_realistic'}},inputs:{}}
 assert.ok(!options.getNodeRatioOptions(node).includes('3:2'))
 options.ensureCompatibleNodeResolution(node)
 assert.equal(node.config.ratio,'16:9')
 assert.deepEqual(node.config.provider_options,{style_preset:'cinematic_realistic'})
})

test('effective audio references including mentions exclude the five-audio Flash channel',()=>{
 const controls=createCanvasModelParameters({enabledModels:ref(models),getVideoReferenceItems:()=>[{}],getEffectiveVideoInputUrls:()=>[],getEffectiveAudioInputUrls:()=>Array(6).fill('https://example.com/audio.mp3'),getVideoEffectiveMode:()=> 'omni_reference',normalizeReferences:()=>[]})
 const node:any={type:'video',config:{model:'token6688-seedance-2-5-special',resolution:'480p',duration:30,generation_mode:'omni_reference'},inputs:{}}
 assert.deepEqual(controls.getNodeResolutionOptions(node),['720p'])
 controls.ensureCompatibleNodeResolution(node)
 assert.equal(node.config.resolution,'720p')
})
