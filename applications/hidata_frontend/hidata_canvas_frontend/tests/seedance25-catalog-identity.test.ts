import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'

const hooks = registerSourceHooks({
  '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'
})
test.after(() => hooks.deregister())

const catalogApi = await import('../src/entities/generation-model/model/catalog.ts')
const sharedApi = await import('../src/shared/api/models.ts')
const { modelByUiValue, modelDisplayName, uniqueModelPickerValues } = catalogApi
const { createCanvasNodeModelCompatibility } = await import('../src/features/canvas/model/node-model-compatibility.ts')
const { createCanvasModelCatalog } = await import('../src/features/canvas/model/model-catalog-controller.ts')

const models: any[] = [
  { code: 'xiaojuzi-seedance-2-5-c3', name: 'seedance2.5', model_type: 'video', capabilities: {} },
  { code: 'jinchuan-seedance-2-5', name: 'seedance2.5', model_type: 'video', capabilities: {} }
]

test('a matching display name never hides the independently priced FullCup family', () => {
  const options = uniqueModelPickerValues(['SD2.5', 'seedance2.5'], models)
  assert.ok(options.includes('seedance2.5'))
  assert.ok(options.includes('SD2.5'))
})

test('catalog refresh never changes a FullCup selection to C3 with the same display name', () => {
  const node: any = { type: 'video', config: { model: 'seedance2.5' }, inputs: {} }
  const compatibility = createCanvasNodeModelCompatibility({
    enabledModels: ref(models), modelCatalogLoaded: ref(true), modelCatalogLoading: ref(false),
    getNodeModelOptions: () => ['SD2.5', 'seedance2.5'],
    getModelDisplayName: (value: string) => modelDisplayName(models, value),
    getPromptReferenceItems: () => [], getVideoReferenceItems: () => [], getEffectiveVideoInputUrls: () => [],
    getVideoEffectiveMode: () => 'text_to_video', videoModeForReferenceCount: () => 't2v',
    ensureCompatibleVideoReferenceMode: () => {}, isAssetReferenceUrl: () => false,
    ensureCompatibleNodeRatio: () => {}, ensureCompatibleNodeDuration: () => {}, ensureCompatibleNodeResolution: () => {},
    normalizeReferences: () => [], resolvePromptMentionAssets: () => ({ audios: [], videos: [] })
  } as any)

  compatibility.ensureCompatibleNodeModel(node)

  assert.equal(modelByUiValue(models, node.config.model)?.code, 'jinchuan-seedance-2-5')
})

test('renamed FullCup stays visible under the public alias in both catalog entry points', () => {
  const renamed = [{ ...models[1], name: 'Seedance2--5' }]
  for (const api of [catalogApi, sharedApi]) {
    assert.equal(api.modelByUiValue(renamed, 'seedance2.5')?.code, 'jinchuan-seedance-2-5')
    assert.equal(api.modelDisplayName(renamed, 'seedance2.5'), 'Seedance2--5')
    assert.equal(api.modelPickerValueForUiValue('seedance2-5'), 'SD2.5')
    assert.equal(api.modelPickerValueForUiValue('seedance2-5-全参'), 'seedance2.5')
    assert.deepEqual(api.uniqueModelPickerValues(['seedance2-5', 'SD2.5', 'seedance2-5-全参', 'seedance2.5'], models), ['SD2.5', 'seedance2.5'])
  }
})

test('the selected badge follows identity even when C3 and FullCup share a label', async () => {
  const catalog = createCanvasModelCatalog({
    fetchEnabledModels: async () => models,
    getCompatibleImageModels: () => [], getCompatibleVideoModels: () => ['SD2.5', 'seedance2.5'],
    getVirtualHumanAssetConfigError: () => '', getVideoEditConfigError: () => ''
  })
  await catalog.ensureModelCatalog()
  const node: any = { type: 'video', config: { model: 'jinchuan-seedance-2-5' }, inputs: {} }
  assert.equal(catalog.isNodeModelSelected(node, 'seedance2.5'), true)
  assert.equal(catalog.isNodeModelSelected(node, 'SD2.5'), false)
  assert.deepEqual(catalog.getNodeModelOptions(node), ['SD2.5', 'seedance2.5'])
})

test('Hi presentation prefixes do not change AI workshop legacy routing identities', () => {
  for (const [label, code] of [
    ['Seedance 2.5 · 特价按秒（AI工坊）', 'token6688-seedance-2-5-promo'],
    ['Seedance 2.5 · 特价按次（AI工坊）', 'token6688-seedance-2-5-special']
  ]) {
    assert.equal(catalogApi.modelCodeForUiValue(label!), code)
    assert.equal(catalogApi.modelCodeForUiValue(`Hi ${label}`), code)
  }
})
