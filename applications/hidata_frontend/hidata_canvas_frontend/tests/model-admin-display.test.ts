import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'

const hooks = registerSourceHooks({ '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}' })
test.after(() => hooks.deregister())
const catalog = await import('../src/entities/generation-model/model/catalog.ts')
const api = await import('../src/shared/api/models.ts')
const { createCanvasModelCatalog } = await import('../src/features/canvas/model/model-catalog-controller.ts')

const row = (code: string, name: string): any => ({ code, name, model_type: 'video', capabilities: {} })
for (const entry of [catalog, api]) {
  test('admin aliases override all previously fixed families without changing selection identities', () => {
    const models = [row('gpt-image-2-text-to-image', 'Hi 产品精绘'), row('doubao-seedance-2-0', 'Hi 动态标准版'), row('ws-grok-video', 'Hi 视频增强版')]
    const before = JSON.stringify(models)
    for (const [value, expected] of [['Image2', '产品精绘'], ['Seedance2.0', '动态标准版'], ['Grok Video（WaveSpeed）', '视频增强版']]) {
      const code = entry.modelCodeForUiValue(value!)
      assert.equal(entry.modelDisplayName(models, value!), expected)
      assert.equal(entry.modelCodeForUiValue(value!), code)
    }
    assert.equal(JSON.stringify(models), before)
  })
  test('historical workshop details use current admin names and distinguish per-call models', () => {
    const models = [row('token6688-seedance-2-5-promo', 'Hi seedance2-5'), row('token6688-seedance-2-5-special', 'Hi seedance2-5 次')]
    for (const [value, name] of [['Seedance 2.5 · 特价按秒（AI工坊）', 'seedance2-5'], ['Seedance 2.5 · 特价按次（AI工坊）', 'seedance2-5 次']]) {
      assert.equal(entry.modelDisplayName(models, value!), name)
      assert.equal(entry.modelDisplayName(models, `Hi ${value}`), name)
      assert.equal(entry.modelDisplayName([], value!), name)
    }
    models[0]!.name = 'Hi 管理员新名-v3'
    assert.equal(entry.modelDisplayName(models, 'Seedance 2.5 · 特价按秒（AI工坊）'), '管理员新名-v3')
  })
  test('provider markers are removed from catalog names, metadata and old details', () => {
    for (const name of ['Hi Seedance 2.5 · 特价按秒（AI工坊）', 'RayiX Seedance2.0', 'MiniMax H3 自部署（FullCup）', 'WaveSpeed Qwen Image Edit', '腾讯云 MiniMax H3']) {
      const label = entry.modelDisplayName([row('test-model', name)], 'test-model')
      assert.doesNotMatch(label, /AI\s*工坊|RayiX|FullCup|WaveSpeed|腾讯云/)
      assert.doesNotMatch(label, /^Hi /)
    }
    assert.equal(entry.modelDisplayName([row('test-model', 'Hi Higgsfield-v2')], 'test-model'), 'Higgsfield-v2')
    const model = row('test-model', 'Hi 产品模型')
    model.capabilities.usage_notes = ['AI工坊支持4秒；最多1张图片', 'WaveSpeed 支持透明图片']
    assert.doesNotMatch(entry.modelPickerMetadata([model], 'test-model').notes.join(' '), /AI工坊|WaveSpeed/)
  })
}

test('an already open Canvas receives an admin rename without losing the catalog on refresh failure', async () => {
  let models = [row('token6688-seedance-2-5-promo', 'Hi seedance2-5')]
  let fail = false
  const controller = createCanvasModelCatalog({ fetchEnabledModels: async () => { if (fail) throw new Error('offline'); return models }, getCompatibleImageModels: () => [], getCompatibleVideoModels: () => [], getVirtualHumanAssetConfigError: () => '', getVideoEditConfigError: () => '' })
  await controller.ensureModelCatalog()
  models = [row('token6688-seedance-2-5-promo', 'Hi 新名字-v4')]
  await controller.refreshModelCatalog()
  assert.equal(controller.getModelDisplayName('Seedance 2.5 · 特价按秒（AI工坊）'), '新名字-v4')
  fail = true
  await controller.refreshModelCatalog()
  assert.equal(controller.getModelDisplayName('token6688-seedance-2-5-promo'), '新名字-v4')
  assert.equal(controller.modelCatalogLoaded.value, true)
  assert.equal(controller.modelCatalogLoading.value, false)
})
