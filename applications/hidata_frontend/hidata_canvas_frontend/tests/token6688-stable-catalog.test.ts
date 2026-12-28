import assert from 'node:assert/strict'
import test from 'node:test'
import fs from 'node:fs'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'

const runtime = globalThis as any
const auth = 'data:text/javascript,' + encodeURIComponent(`
 export const getCachedUser = () => ({ id: 7193 });
 export const hasAuthSession = () => true;
 export const authFetch = (url) => globalThis.stableCatalogFetch(url);
`)
const hooks = registerSourceHooks({ '/shared/api/auth': auth })
test.after(() => { hooks.deregister(); delete runtime.stableCatalogFetch })
const catalog = await import('../src/entities/generation-model/model/catalog.ts')
const api = await import('../src/shared/api/models.ts')
const { createCanvasModelCatalog } = await import('../src/features/canvas/model/model-catalog-controller.ts')
const { createCanvasNodeModelCompatibility } = await import('../src/features/canvas/model/node-model-compatibility.ts')
const models = JSON.parse(fs.readFileSync(new URL('./fixtures/token6688-stable-video.json', import.meta.url), 'utf8'))

test('existing standard, Fast and Mini selections resolve the new preferred provider', () => {
 for (const entry of [catalog, api]) {
  for (const suffix of ['', '-fast', '-mini']) {
   const code = 'token6688-stable-seedance-2-0' + suffix
   for (const oldCode of ['doubao-seedance-2-0' + suffix, 'jinchuan-seedance-2-0' + suffix]) {
    assert.equal(entry.modelByUiValue(models, oldCode)?.code, code)
   }
   const alias = 'Seedance2.0' + suffix.replace('-', ' ')
   assert.equal(entry.modelByUiValue(models, alias)?.code, code)
  }
 }
})

test('all eleven stable variants remain separate selectable Canvas choices', async () => {
 const compatibility = createCanvasNodeModelCompatibility({
  enabledModels: ref(models), modelCatalogLoaded: ref(true), modelCatalogLoading: ref(false),
  getNodeModelOptions: () => [], getModelDisplayName: (value: string) => value,
  getPromptReferenceItems: () => [], getVideoReferenceItems: () => [], getEffectiveVideoInputUrls: () => [],
  getVideoEffectiveMode: () => 'text_to_video', videoModeForReferenceCount: () => 't2v',
  ensureCompatibleVideoReferenceMode: () => {}, isAssetReferenceUrl: () => false,
  ensureCompatibleNodeRatio: () => {}, ensureCompatibleNodeDuration: () => {}, ensureCompatibleNodeResolution: () => {},
  normalizeReferences: () => [], resolvePromptMentionAssets: () => ({ audios: [], videos: [] })
 } as any)
 const state = createCanvasModelCatalog({
  fetchEnabledModels: async () => models,
  getCompatibleImageModels: () => [],
  getCompatibleVideoModels: compatibility.getCompatibleVideoModels,
  getVirtualHumanAssetConfigError: () => '', getVideoEditConfigError: () => ''
 })
 await state.ensureModelCatalog()
 const values = state.getNodeModelOptions({ type: 'video', config: {}, inputs: {} } as any)
 assert.equal(values.length, 11)
 assert.deepEqual(new Set(values.map((value: string) => catalog.modelByUiValue(models, value)?.code)), new Set(models.map((model: any) => model.code)))
})

const firstPage = Array.from({ length: 100 }, (_, index) => ({
 id: index + 1, code: `existing-${index}`, name: `Existing ${index}`, model_type: 'text', capabilities: {}
}))
const response = (items: any[], total = 111) => ({ ok: true, json: async () => ({ items, total }) })

test('late model IDs load from the second page before catalog results are returned', async () => {
 const requests: string[] = []
 runtime.stableCatalogFetch = async (url: string) => {
  requests.push(url)
  if (url.includes('pricing-policy')) return { ok: true, json: async () => ({ data: { version: 1 } }) }
  return response(url.includes('offset=100') ? models : firstPage)
 }
 const result = await api.fetchEnabledModels({ force: true })
 assert.equal(result.length, 111)
 assert.equal(result.filter(model => model.code.startsWith('token6688-stable-')).length, 11)
 assert.ok(requests.includes('/api/ai/models?offset=100&limit=100'))
})

test('a failed or unexpectedly empty later page is never accepted as a complete catalog', async () => {
 for (const empty of [false, true]) {
  runtime.stableCatalogFetch = async (url: string) => {
   if (url.includes('pricing-policy')) return { ok: false, json: async () => ({}) }
   if (!url.includes('offset=100')) return response(firstPage)
   return empty ? response([]) : { ok: false, json: async () => ({ message: 'later page failed' }) }
  }
  await assert.rejects(api.fetchEnabledModels({ force: true }), /later page failed|模型目录加载不完整/)
 }
})
