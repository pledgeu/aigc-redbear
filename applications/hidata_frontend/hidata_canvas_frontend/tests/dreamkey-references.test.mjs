import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const hooks = registerSourceHooks({
  '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'
})
test.after(() => hooks.deregister())
const combined = process.env.CANVAS_COMBINED_FRONTEND
const root = combined ? pathToFileURL(combined + '/src/') : new URL('../src/', import.meta.url)
const load = (dev, production) => import(new URL('features/canvas/model/' + (combined ? production : dev) + '.ts', root).href)
const { createCanvasReferenceResolver } = await load('reference-resolver', 'referenceResolver')
const { createCanvasReferenceGraph } = await load('reference-graph', 'referenceGraph')
const { createCanvasModelCatalog } = await load('model-catalog-controller', 'modelCatalogController')
const { createCanvasNodeModelCompatibility } = await load('node-model-compatibility', 'nodeModelCompatibility')
const { buildCanvasRunNodePayload } = await load('workflow-payload', 'workflowPayload')
const code = 'dreamkey-seedance-2-5'
const hispeed = 'hispeed-seedance-2-5'
const modes = ['text_to_video', 'image_to_video', 'first_last_frame', 'reference_to_video']
const capabilities = { modes, max_reference_images: 30, max_reference_videos: 10, max_reference_audios: 10, max_reference_materials: 50 }
const noop = () => {}

function setup({ model = code, audio = 0, image = 0, video = 0, mention = false, mode = 'text_to_video', caps = {} } = {}) {
  const node = { id: 'target', type: 'video', config: { model, generation_mode: mode, generation_mode_manual: true, duration: 6 },
    inputs: { prompt: 'ocean' }, data: {}, outputs: {} }
  const nodes = [node], edges = []
  const mentions = { images: [], audios: [], videos: [] }
  for (const [count, kind, type, port] of [[audio, 'audio', 'music', 'audio_url'], [video, 'video', 'video', 'video_url'], [image, 'image', 'image', 'reference_images']]) {
    for (let i = 0; i < count; i++) {
      const id = kind + i, url = '/api/upload/content/' + (nodes.length + 10)
      nodes.push({ id, type, status: 'succeeded', outputUrl: url, outputs: { [kind + '_url']: url }, inputs: {}, data: {}, config: {} })
      edges.push({ source: id, target: node.id, targetInput: port, sourceOutput: kind + '_url' })
      if (mention) mentions[kind + 's'].push({ nodeId: id, url })
    }
  }
  const graph = { getNodes: () => nodes, getEdges: () => edges }
  const helpers = createCanvasReferenceGraph(graph)
  const resolver = createCanvasReferenceResolver({
    ...graph, ...helpers, getArkAssets: () => [], getNodeVideoPoster: () => '',
    getModelModes: () => caps.modes || modes, resolveMentionAssets: () => mentions
  })
  const catalog = createCanvasModelCatalog({ getCompatibleVideoModels: target => picker.getCompatibleVideoModels(target) })
  catalog.enabledModels.value = [
    { code: model, name: '独立线路', model_type: 'video', capabilities: { ...capabilities, ...caps } },
    { code: 'no-audio', name: '无音频', model_type: 'video', capabilities: { ...capabilities, max_reference_audios: 0 } }
  ]
  catalog.modelCatalogLoaded.value = true
  const picker = createCanvasNodeModelCompatibility({
    ...catalog, ...resolver, ...helpers, resolvePromptMentionAssets: () => mentions,
    ensureCompatibleNodeRatio: noop, ensureCompatibleNodeDuration: noop, ensureCompatibleNodeResolution: noop
  })
  const run = () => buildCanvasRunNodePayload(node, {
    ...resolver, nodes, edges, zoom: 1, panX: 0, panY: 0,
    buildNodeExecutionInputs: target => ({ ...target.inputs, ...resolver.buildVideoReferencePayload(target) })
  }).nodes[0]
  return { node, nodes, edges, mentions, resolver, picker, catalog, options: () => catalog.getNodeModelOptions(node), run }
}

test('CRB labels preserve current and legacy saved selections and submitted model codes', () => {
  const label = 'www.aicrb.com · seedance2.5'
  for (const model of [hispeed, 'redbearhub-seedance-2-5']) {
    const { node, catalog, picker, run } = setup({ model })
    for (const name of [label, 'RedBear Hub seedance2.5', 'Hi RedBear Hub seedance2.5', 'HiSpeed seedance2.5', 'Hi Speed seedance2.5', 'Hi Seedance 2.5 · HiSpeed']) {
      catalog.enabledModels.value[0].name = name
      assert.equal(catalog.getModelDisplayName(model), label)
      assert.equal(picker.getNodeSelectedModelDisplayName(node), label)
      assert.equal(run().videoModel, model)
    }
    catalog.enabledModels.value.shift()
    assert.equal(catalog.getModelDisplayName(model), label)
    assert.equal(picker.isNodeSelectedModelDisabled(node), true)
  }
})

test('HiSpeed and DreamKey preserve separate selections with image, video and audio references', () => {
  const { node, catalog, options, picker, resolver, run, mentions } = setup({
    model: hispeed, audio: 2, video: 2, image: 2, mention: true, mode: 'first_last'
  })
  catalog.enabledModels.value.push({ ...catalog.enabledModels.value[0], code })
  assert.deepEqual(options(), [hispeed, code])
  picker.ensureCompatibleNodeModel(node)
  const submitted = run()
  assert.equal(submitted.videoModel, hispeed)
  assert.equal(submitted.generation_mode, 'omni_reference')
  assert.deepEqual(submitted.inputs.audio_urls, mentions.audios.map(item => item.url))
  assert.deepEqual(submitted.inputs.reference_image_roles.map(item => item.role), ['reference_image', 'reference_image'])
  assert.deepEqual(resolver.getEffectiveVideoInputUrls(node), mentions.videos.map(item => item.url))
  catalog.enabledModels.value.shift()
  assert.deepEqual(options(), [code])
  picker.ensureCompatibleNodeModel(node)
  assert.equal(node.config.model, hispeed)
  assert.equal(picker.isNodeSelectedModelDisabled(node), true)
})

test('RedBear Hub lip sync retains its video and audio inputs in video editing mode', () => {
  const model = 'redbearhub-kling-lip-sync'
  const caps = {
    modes: ['video_to_video'], max_reference_images: 0, max_reference_videos: 1, max_reference_audios: 1,
    file_inputs: { roles: [{ type: 'video', required: true }, { type: 'audio', required: true }] },
  }
  const incomplete = setup({ model, video: 1, mode: 'video_edit', caps })
  assert.equal(incomplete.picker.isNodeSelectedModelDisabled(incomplete.node), true)
  assert.equal(incomplete.picker.getNodeModelDisabledReason(incomplete.node, model), '请添加参考音频')
  const s = setup({ model, video: 1, audio: 1, mode: 'video_edit', caps })
  assert.equal(s.picker.isNodeSelectedModelDisabled(s.node), false)
  assert.ok(s.options().includes(model))
  assert.equal(s.resolver.getVideoEffectiveMode(s.node), 'video_edit')
  assert.equal(s.resolver.getEffectiveVideoInputUrls(s.node).length, 1)
  assert.deepEqual(s.run().inputs.audio_urls, [s.nodes[1].outputUrl])
})

test('HiSpeed keeps explicit frame roles and pure text generation', () => {
  assert.equal(setup({ model: hispeed }).run().generation_mode, 'text_to_video')
  for (const image of [1, 2]) {
    const mode = image === 1 ? 'first_frame' : 'first_last'
    const submitted = setup({ model: hispeed, mode, image }).run()
    assert.equal(submitted.generation_mode, mode)
    assert.deepEqual(submitted.inputs.reference_image_roles.map(item => item.role), ['first_frame', 'last_frame'].slice(0, image))
  }
})

test('HiSpeed respects catalog limits and blocks unfinished audio without dropping the reference', () => {
  const { node, nodes, resolver, options, picker, run } = setup({ model: hispeed, audio: 1 })
  nodes[1].data.uploadPending = true
  nodes[1].outputUrl = nodes[1].outputs.audio_url = 'blob:pending'
  assert.deepEqual(options(), [hispeed])
  assert.match(resolver.getVideoEditConfigError(node), /上传/)
  assert.deepEqual(run().inputs.audio_urls, [])
  assert.equal(picker.isNodeSelectedModelDisabled(node), false)
  const overflow = setup({ model: hispeed, audio: 2, caps: { max_reference_audios: 1 } })
  assert.equal(overflow.picker.isNodeSelectedModelDisabled(overflow.node), true)
  assert.deepEqual(overflow.options(), [])
})

for (const mention of [true, false]) {
  test('DreamKey keeps a single ' + (mention ? '@audio' : 'connected audio') + ' in omni mode', () => {
    const { node, nodes, options, picker, resolver, run } = setup({ audio: 1, mention })
    node.inputs.audio_url = nodes[1].outputUrl
    assert.deepEqual(options(), [code])
    picker.ensureCompatibleNodeModel(node)
    assert.equal(node.config.model, code)
    assert.equal(resolver.isVideoGenerationModeSupported(node, 'text_to_video'), false)
    assert.equal(resolver.getVideoEditConfigError(node), '')
    const submitted = run()
    assert.equal(submitted.generation_mode, 'omni_reference')
    assert.equal(submitted.inputs.generation_mode, 'omni_reference')
    assert.deepEqual(submitted.inputs.audio_urls, [nodes[1].outputUrl])
    assert.equal(submitted.inputs.audio_url, nodes[1].outputUrl)
    assert.equal(submitted.duration, 6)
  })
}

test('DreamKey keeps six source images and one audio track on a 30-second vertical request', () => {
  const { node, nodes, options, resolver, run } = setup({ audio: 1, image: 6, mention: true, mode: 'first_last' })
  Object.assign(node.config, { duration: 30, ratio: '9:16', generate_audio: true })
  Object.assign(node.inputs, { audio_url: nodes[1].outputUrl, audio_urls: [nodes[1].outputUrl] })
  assert.deepEqual(options(), [code])
  assert.equal(resolver.getVideoEditConfigError(node), '')
  const submitted = run()
  assert.equal(submitted.generation_mode, 'omni_reference')
  assert.equal(submitted.duration, 30)
  assert.equal(submitted.ratio, '9:16')
  assert.equal(submitted.generate_audio, true)
  assert.deepEqual(submitted.inputs.audio_urls, [nodes[1].outputUrl])
  assert.deepEqual(submitted.inputs.reference_image_roles,
    nodes.slice(2).map(source => ({ url: source.outputUrl, role: 'reference_image' })))
})

test('DreamKey sends all distinct audio references with ordinary images instead of first/last roles', () => {
  const { node, nodes, mentions, options, run } = setup({ audio: 3, image: 2, mention: true, mode: 'first_last' })
  node.inputs.audio_url = '/api/upload/content/999'
  node.inputs.audio_urls = ['/api/upload/content/999']
  mentions.audios.reverse()
  assert.deepEqual(options(), [code])
  const { inputs } = run()
  assert.deepEqual(inputs.audio_urls, [nodes[3].outputUrl, nodes[2].outputUrl, nodes[1].outputUrl])
  assert.equal(inputs.audio_url, nodes[3].outputUrl)
  assert.deepEqual(inputs.reference_image_roles.map(item => item.role), ['reference_image', 'reference_image'])
})

for (const audio of [0, 1]) {
  test('DreamKey @video selects reference mode without requiring video editing, audio count ' + audio, () => {
    const { options, run, node, resolver, mentions } = setup({ video: 1, audio, mention: true })
    assert.ok(options().includes(code))
    assert.equal(run().generation_mode, 'omni_reference')
    assert.deepEqual(resolver.getEffectiveVideoInputUrls(node), [mentions.videos[0].url])
  })
}

test('DreamKey keeps server limits and cannot silently drop a pending audio source', () => {
  for (const fixture of [{ audio: 11 }, { audio: 2, caps: { max_reference_audios: 1 } },
    { audio: 1, caps: { max_reference_audios: 0 } }, { video: 11 }, { image: 31, audio: 1 }]) {
    const { node, picker, options } = setup(fixture)
    assert.ok(!options().includes(code))
    assert.ok(picker.isNodeSelectedModelDisabled(node))
  }
  const { node, nodes, resolver } = setup({ audio: 1 })
  nodes[1].outputUrl = 'blob:pending'
  nodes[1].data.uploadPending = true
  assert.match(resolver.getVideoEditConfigError(node), /上传/)
})

test('plain text, explicit paired frames and other models retain their existing behavior', () => {
  assert.equal(setup().run().generation_mode, 'text_to_video')
  assert.equal(setup({ image: 2, mode: 'first_last' }).run().generation_mode, 'first_last')
  const { node, resolver } = setup({ audio: 1, mention: true })
  node.config.model = 'no-audio'
  assert.equal(resolver.getVideoEffectiveMode(node), 'text_to_video')
  assert.equal(resolver.buildVideoReferencePayload(node).audio_urls, undefined)
})

for (const status of ['uploading', 'failed']) {
  test('DreamKey remains selectable while a local audio preview is ' + status + ', without submitting the preview', () => {
    for (const image of [0, 1]) {
      for (const mention of [true, false]) {
        const { node, nodes, mentions, options, picker, resolver, run } = setup({ audio: 1, image, mention })
        const audio = nodes[1]
        audio.status = status
        audio.data.uploadPending = true
        audio.outputUrl = audio.outputs.audio_url = node.inputs.audio_url = 'blob:preview'
        if (mention) mentions.audios[0].url = audio.outputUrl
        node.config.model = 'no-audio'
        assert.deepEqual(options(), [code])
        node.config.model = code
        picker.ensureCompatibleNodeModel(node)
        assert.equal(picker.isNodeSelectedModelDisabled(node), false)
        assert.equal(resolver.getVideoEffectiveMode(node), 'omni_reference')
        assert.match(resolver.getVideoEditConfigError(node), /上传/)
        assert.deepEqual(run().inputs.audio_urls, [])
        assert.equal(run().inputs.audio_url, undefined)
        audio.outputUrl = audio.outputs.audio_url = '/api/upload/content/25'
        if (mention) mentions.audios[0].url = audio.outputUrl
        audio.status = 'succeeded'
        audio.data.uploadPending = false
        assert.deepEqual(options(), [code])
        assert.equal(resolver.getVideoEditConfigError(node), '')
        assert.deepEqual(run().inputs.audio_urls, [audio.outputUrl])
      }
    }
  })
}

test('a local preview without a live edge cannot silently turn into a text-only generation', () => {
  for (const kind of ['audio', 'video']) {
    const { node, options, resolver } = setup()
    node.inputs[kind + '_url'] = 'blob:local'
    assert.ok(options().includes(code))
    assert.match(resolver.getVideoEditConfigError(node), /上传/)
  }
})

test('pending media counts toward catalog limits and does not expose hidden or unavailable DreamKey routes', () => {
  for (const kind of ['audio', 'video']) {
    const { node, nodes, options, catalog, picker } = setup({ [kind]: 2, caps: { ['max_reference_' + kind + 's']: 1 } })
    const preview = nodes[2]
    preview.data.uploadPending = true
    preview.outputUrl = preview.outputs[kind + '_url'] = 'blob:pending'
    assert.ok(!options().includes(code))
    assert.ok(picker.isNodeSelectedModelDisabled(node))
    catalog.enabledModels.value[0].capabilities['max_reference_' + kind + 's'] = 2
    assert.ok(options().includes(code))
    catalog.enabledModels.value[0].is_hidden = true
    assert.ok(!options().includes(code))
    catalog.enabledModels.value.shift()
    assert.ok(!options().includes(code))
  }
})

test('toolbar audio uses the live edge before a prompt mention or cached input exists', () => {
  const { nodes, options, resolver, node } = setup({ audio: 1 })
  const source = nodes[1]
  source.status = 'uploading'
  source.data.uploadPending = true
  source.outputUrl = source.outputs.audio_url = 'blob:toolbar'
  assert.deepEqual(options(), [code])
  assert.match(resolver.getVideoEditConfigError(node), /上传/)
  source.status = 'succeeded'
  source.data.uploadPending = false
  source.outputUrl = source.outputs.audio_url = '/api/upload/content/26'
  assert.deepEqual(options(), [code])
  assert.deepEqual(resolver.getEffectiveAudioInputUrls(node), [source.outputUrl])
})
