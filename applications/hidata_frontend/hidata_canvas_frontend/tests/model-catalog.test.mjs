import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'

const hooks = registerSourceHooks({
  '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>({id:9});export const authFetch=url=>globalThis.catalogPage(url)'
})
test.after(() => { hooks.deregister(); delete globalThis.catalogPage })

const { createCanvasModelCatalog } = await import('../src/features/canvas/model/model-catalog-controller.ts')
const { createCanvasNodeModelCompatibility } = await import('../src/features/canvas/model/node-model-compatibility.ts')
const { createCanvasModelParameters } = await import('../src/features/canvas/model/model-parameters.ts')
const { buildCanvasRunNodePayload } = await import('../src/features/canvas/model/workflow-payload.ts')
const catalog = await import('../src/entities/generation-model/model/catalog.ts')
const { filterModelParameters } = catalog
const { updateCatalogField } = await import('../src/features/canvas/model/catalog-fields.ts')
const sharedModels = await import('../src/shared/api/models.ts')
const { fetchEnabledModels } = sharedModels

const model = (code, model_type, capabilities = {}, default_params = {}) => ({
  code, name: code, provider: { code: 'redbearhub' }, model_type, capabilities, default_params,
})
const video = model('redbearhub-seedance-2-5', 'video', { modes: ['text_to_video'] }, {
  duration: 8, ratio: '16:9', resolution: '480p', generate_audio: false,
})
const node = type => ({ type, config: { model: '' }, inputs: {} })
function setup(models) {
  const noop = () => {}
  const catalog = createCanvasModelCatalog({
    getCompatibleVideoModels: target => picker.getCompatibleVideoModels(target),
    getCompatibleImageModels: target => picker.getCompatibleImageModels(target),
  })
  catalog.enabledModels.value = models
  catalog.modelCatalogLoaded.value = true
  const picker = createCanvasNodeModelCompatibility({
    ...catalog,
    getVideoReferenceItems: () => [], getPromptReferenceItems: () => [],
    getEffectiveVideoInputUrls: () => [], getVideoEffectiveMode: () => 'text_to_video',
    resolvePromptMentionAssets: () => ({ audios: [], videos: [] }), normalizeReferences: () => [],
    ensureCompatibleVideoReferenceMode: noop, ensureCompatibleNodeRatio: noop,
    ensureCompatibleNodeDuration: noop, ensureCompatibleNodeResolution: noop,
  })
  return { ...catalog, ...picker }
}

test('canvas and storyboard pickers format CRB codes and notes without modifying the catalog', () => {
  const code = 'redbearhub-happyhorse-1.1-i2v'
  const note = '详见 hub.redbearai.com'
  for (const picker of [catalog, sharedModels]) {
    const entry = model(code, 'video', { usage_notes: [note] })
    const label = 'www.aicrb.com · happyhorse-1.1-i2v'
    assert.equal(picker.modelDisplayName([entry], code), label)
    assert.equal(picker.modelDisplayName([], code), label)
    assert.deepEqual(picker.modelPickerMetadata([entry], code).notes, ['详见 www.aicrb.com'])
    assert.equal(entry.code, code)
    assert.equal(entry.name, code)
    assert.deepEqual(entry.capabilities.usage_notes, [note])
    entry.name = 'HappyHorse 1.1 图生视频'
    assert.equal(picker.modelDisplayName([entry], code), entry.name)
  }
})

test('empty account and a single RedBear Hub video never suggest legacy models', () => {
  const state = setup([])
  for (const type of ['image', 'text', 'music', 'video', 'scene3d']) {
    const n = node(type)
    state.selectInitialModel(n)
    assert.deepEqual(state.getNodeModelOptions(n), [])
    assert.equal(n.config.model, '')
    assert.equal(state.isNodeSelectedModelDisabled(n), true)
  }
  state.enabledModels.value = [video]
  const n = node('video')
  state.selectInitialModel(n)
  assert.deepEqual(state.getNodeModelOptions(n), [video.code])
  assert.deepEqual(n.config, { model: video.code, ...video.default_params })
  const saved = node('video')
  saved.config.model = 'Seedance2.0'
  state.selectInitialModel(saved)
  assert.equal(saved.config.model, 'Seedance2.0')
  assert.equal(state.isNodeSelectedModelDisabled(saved), true)
})

test('text, image and TTS models use independent identifiers and require a voice when no default exists', () => {
  const text = model('redbearhub-chat', 'text')
  const image = model('redbearhub-gpt-image-2', 'image', { modes: ['text_to_image'] })
  const tts = model('redbearhub-doubao-tts-2.0', 'audio', {
    parameter_schema: { voice: { type: 'string', title: '音色' }, speed: {type: 'string', enum: ['1', '2']} },
    required_parameters: ['voice'],
  }, { speed: '1' })
  const state = setup([text, image, tts])
  for (const entry of [text, image, tts]) {
    const n = node(entry === tts ? 'music' : entry.model_type)
    state.selectInitialModel(n)
    assert.equal(n.config.model, entry.code)
    if (entry === tts) {
      assert.equal(state.isNodeSelectedModelDisabled(n), true)
      assert.equal(state.getNodeModelDisabledReason(n, tts.code), '请填写音色')
      const [voice, speed] = state.nodeCatalogFields(n)
      assert.equal(speed.value, '1')
      n.config.params = updateCatalogField(n.config.params, voice, 'my-voice')
      assert.deepEqual(n.config.params, { voice: 'my-voice' })
    }
    assert.equal(state.isNodeSelectedModelDisabled(n), false)
  }
})

test('all 162 models load before selecting a route at the end of the catalog', async () => {
  const rows = [...Array.from({length: 161}, (_, i) => model('redbearhub-chat-' + i, 'text')), video]
  const offsets = []
  globalThis.catalogPage = async url => {
    if (url.includes('pricing-policy')) return { ok: false, json: async () => ({}) }
    const offset = Number(new URL(url, 'http://localhost').searchParams.get('offset'))
    offsets.push(offset)
    return { ok: true, json: async () => ({ items: rows.slice(offset, offset + 100), total: rows.length }) }
  }
  const result = await fetchEnabledModels({ force: true })
  assert.deepEqual(offsets, [0, 100])
  assert.equal(result.length, 162)
  assert.deepEqual(setup(result).getNodeModelOptions(node('video')), [video.code])
})

test('audio draft hydration preserves a custom voice without injecting a legacy speaker or format', async () => {
  const { hydrateCanvasWorkflowNodes, hydrateCanvasDraftNodes } = await import('../src/features/canvas/model/workflow-hydration.ts')
  const draft = { type: 'music', config: { model: 'redbearhub-gemini-tts', params: { voice: 'Leda', response_format: 'wav' } } }
  for (const hydrate of [hydrateCanvasWorkflowNodes, hydrateCanvasDraftNodes]) {
    const [restored] = hydrate([draft], () => ({}))
    assert.equal(restored.config.speaker, undefined)
    assert.equal(restored.config.output_format, undefined)
    assert.deepEqual(restored.config.params, draft.config.params)
  }
})

test('image controls and quote payloads distinguish aspect, tier and pixel size', () => {
  for (const [sizes, resolutions, ratio, tier, expected] of [
    [['1:1', '16:9'], ['2k', '4k'], '16:9', '4k', '16:9'],
    [['1:1', '16:9'], [], '16:9', '', '16:9'],
    [['1K', '2K'], [], '16:9', '2K', '2K'],
    [['1024x1024', '1792x1024'], [], '', '1792x1024', '1792x1024'],
    [[], ['1K', '2K'], '16:9', '2K', undefined],
  ]) {
    const entry = model('redbearhub-image', 'image', {
      sizes, resolutions, ratios: ['1:1', '16:9'], modes: ['text_to_image'],
      parameters: [...(sizes.length ? ['size'] : []), ...(resolutions.length ? ['resolution'] : [])],
    }, { size: sizes[0], resolution: resolutions[0], aspect_ratio: '1:1' })
    const state = setup([entry])
    const rules = createCanvasModelParameters(state)
    const n = { ...node('image'), id: 'n' }
    state.selectInitialModel(n)
    assert.equal(n.config.ratio, '1:1')
    assert.deepEqual(rules.getNodeResolutionOptions(n), resolutions.length ? resolutions : sizes[0]?.includes(':') ? [] : sizes)
    Object.assign(n.config, { ratio, resolution: tier, size: 'stale' })
    rules.ensureCompatibleNodeResolution(n)
    const payload = buildCanvasRunNodePayload(n, {
      nodes: [n], edges: [],
      buildNodeExecutionInputs: () => filterModelParameters([entry], entry.code, { ...n.config, size: n.config.resolution }),
    }).nodes[0]
    assert.equal(payload.imageSize, expected)
    assert.equal(payload.inputs.size, expected)
    assert.equal(payload.config.size, expected)
    assert.equal(payload.resolution, tier)
  }
})

test('text limits, reasoning choices and music duration follow the selected schema', async () => {
  const text = model('redbearhub-chat', 'text', {
    parameter_schema: {
      max_tokens: { type: 'integer', minimum: 1, maximum: 8192, default: 512 },
      reasoning_effort: { type: 'string', enum: ['low', 'high'], default: 'high' },
    },
  })
  const music = model('redbearhub-music', 'audio', {
    parameter_schema: { duration: { type: 'integer', minimum: 10, maximum: 360 } },
  })
  const state = setup([text, music])
  const n = node('text')
  state.selectInitialModel(n)
  const [tokens, reasoning] = state.nodeCatalogFields(n)
  assert.equal(tokens.value, 512)
  assert.equal(reasoning.value, 'high')
  n.config.params = updateCatalogField(undefined, tokens, '16384')
  assert.equal(state.isNodeSelectedModelDisabled(n), true)
  n.config.params = updateCatalogField(n.config.params, tokens, '8192')
  assert.equal(state.isNodeSelectedModelDisabled(n), false)
  const { createCanvasAudioModelConfig } = await import('../src/features/canvas/model/audio-model-config.ts')
  const song = node('music')
  song.config.duration = 5
  state.selectInitialModel(song)
  createCanvasAudioModelConfig(state.enabledModels).applyAudioModelConfig(song, true)
  assert.equal(song.config.duration, undefined)
  const [duration] = state.nodeCatalogFields(song)
  assert.equal(duration.value, undefined)
  song.config.params = updateCatalogField(undefined, duration, '30')
  assert.deepEqual(song.config.params, { duration: 30 })
})
