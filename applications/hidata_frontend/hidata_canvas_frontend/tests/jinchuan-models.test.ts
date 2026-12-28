import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({
  "/shared/api/auth": "data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error('Unexpected network')}"
})
test.after(() => hooks.deregister())
const { getSupportedVideoGenerationModes, videoModelCapabilities } = await import('../src/features/canvas/model/generation-catalog.ts')
const { createCanvasModelParameters } = await import('../src/features/canvas/model/model-parameters.ts')
const { isModelVisible, modelPickerValueForUiValue, modelByUiValue } = await import('../src/entities/generation-model/model/catalog.ts')

test('seedance2.5 and SD2.5 keep their distinct billing capabilities', () => {
  assert.deepEqual(videoModelCapabilities['seedance2.5'].modes, ['t2v', 'r2v'])
  assert.deepEqual(videoModelCapabilities['seedance2.5'].resolutions, ['480p', '720p', '1080p'])
  assert.ok(videoModelCapabilities['seedance2.5'].durations?.includes(4))
  assert.deepEqual(videoModelCapabilities['SD2.5'].modes, ['t2v', 'r2v'])
  assert.match(videoModelCapabilities['SD2.5'].usageNotes.join(' '), /5–30秒/)
  assert.ok(videoModelCapabilities['Seedance2.5'].modes.includes('v2v'), 'Ark capability is a separate channel')
})

test('switching fast/mini back to Ark keeps both models selectable and distinct', () => {
  for (const variant of ['fast', 'mini']) {
    const code = 'doubao-seedance-2-0-' + variant
    assert.equal(modelPickerValueForUiValue(code), 'Seedance2.0 ' + variant)
    assert.equal(isModelVisible({code, model_type: 'video', provider: {code: 'huoshanfangzhou'}} as any), true)
  }
})

test('FullCup video references never advertise native editing or extension', () => {
  for (const code of ['jinchuan-seedance-2-0-fast', 'jinchuan-seedance-2-0-mini', 'jinchuan-wan-3-0']) {
    assert.deepEqual(getSupportedVideoGenerationModes(code, code, ['reference_to_video', 'video_to_video']), ['omni_reference'])
  }
  for (const code of ['jinchuan-seedance-2-0', 'jinchuan-kling-4']) {
    const modes = getSupportedVideoGenerationModes(code, code, ['text_to_video', 'image_to_video', 'reference_to_video', 'first_last_frame'])
    assert.ok(modes.includes('first_last'))
    assert.ok(modes.includes('text_to_video'))
    assert.ok(!modes.includes('video_edit'))
  }
})

test('FullCup SD2.0 exposes its 4K tier and frame aspect ratio follows input', () => {
  const code = 'jinchuan-seedance-2-0'
  const enabledModels = ref<any[]>([{code, capabilities: {resolutions: ['480p', '720p', '1080p', '4k']}}])
  const controls = createCanvasModelParameters({enabledModels, getVideoReferenceItems: () => [{}],
    getEffectiveVideoInputUrls: () => [], getVideoEffectiveMode: () => 'first_last', normalizeReferences: () => []})
  const node: any = {type: 'video', config: {model: 'Seedance2.0', resolution: '4k'}, inputs: {}}
  assert.equal(modelByUiValue(enabledModels.value, 'Seedance2.0')?.code, code)
  assert.ok(controls.getNodeResolutionOptions(node).includes('4k'))
  controls.ensureCompatibleNodeResolution(node)
  assert.equal(node.config.resolution, '4k')
  assert.equal(controls.getNodeVideoParameterConstraint(node, 'ratio')?.valueLabel, '跟随首帧图片')
})

test('MiniMax family alias uses FullCup limits after provider switching', () => {
  const code = 'jinchuan-minimax-h3'
  const controls = createCanvasModelParameters({enabledModels: ref<any[]>([{code, capabilities: {
    resolutions: ['768p'], ratios: ['16:9', '9:16', '1:1'], durations: [4, 5, 6]}}]),
    getVideoReferenceItems: () => [{}], getEffectiveVideoInputUrls: () => [],
    getVideoEffectiveMode: () => 'omni_reference', normalizeReferences: () => []})
  const node: any = {type: 'video', config: {model: 'MiniMax H3'}, inputs: {}}
  assert.deepEqual(controls.getNodeResolutionOptions(node), ['768p'])
  assert.deepEqual(controls.getNodeDurationOptions(node), [4, 5, 6])
  assert.equal(controls.getNodeVideoParameterConstraint(node, 'ratio'), null)
})

test('seedance2.5 video selection follows server capability for old and new backends', async () => {
  const { createCanvasNodeModelCompatibility } = await import('../src/features/canvas/model/node-model-compatibility.ts')
  const enabledModels = ref<any[]>([{code:'xiaojuzi-seedance-2-5-full',model_type:'video',capabilities:{max_reference_videos:10}}])
  const compatibility = createCanvasNodeModelCompatibility({
    enabledModels, modelCatalogLoaded:ref(true), modelCatalogLoading:ref(false),
    getNodeModelOptions:()=>['seedance2.5'],getModelDisplayName:(s:string)=>s,
    getPromptReferenceItems:()=>[],getVideoReferenceItems:()=>[],getEffectiveVideoInputUrls:()=>['https://example.com/ref.mp4'],
    getVideoEffectiveMode:()=> 'omni_reference',videoModeForReferenceCount:()=> 'omni_reference',
    ensureCompatibleVideoReferenceMode:()=>{}, isAssetReferenceUrl:()=>false,
    ensureCompatibleNodeRatio:()=>{},ensureCompatibleNodeDuration:()=>{},ensureCompatibleNodeResolution:()=>{},
    normalizeReferences:()=>[],resolvePromptMentionAssets:()=>({audios:[],videos:[]})
  } as any)
  const node:any={type:'video',config:{model:'seedance2.5'},inputs:{}}
  assert.equal(compatibility.isNodeModelOptionDisabled(node,'seedance2.5'),false)
  enabledModels.value[0].capabilities.max_reference_videos=0
  assert.equal(compatibility.isNodeModelOptionDisabled(node,'seedance2.5'),true)
})
