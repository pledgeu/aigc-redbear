import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'
import { readFileSync } from 'node:fs'
import { compile } from '@vue/compiler-dom'
import * as Vue from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'

const hooks = registerSourceHooks({
  '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'
})
test.after(() => hooks.deregister())
const combined = process.env.CANVAS_COMBINED_FRONTEND
const src = combined ? pathToFileURL(combined + '/src/') : new URL('../src/', import.meta.url)
const model = new URL('features/canvas/model/', src)
const { createCanvasReferenceResolver } = await import(new URL(combined ? 'referenceResolver.ts' : 'reference-resolver.ts', model).href)
const { createCanvasReferenceGraph } = await import(new URL(combined ? 'referenceGraph.ts' : 'reference-graph.ts', model).href)
const page = readFileSync(new URL(combined ? 'pages/canvas/canvas.vue' : 'pages/canvas/CanvasPage.vue', src), 'utf8')
const modeBar = page.match(/<nav\s+v-if="node.type === 'video'"\s+class="canvas-video-mode-bar"[\s\S]*?<\/nav>/)![0]
const render = new Function('Vue', compile(modeBar).code)(Vue)
const modes = ['text_to_video', 'image_to_video', 'first_last', 'reference_to_video']

function fixture(count: number, capabilities = modes, port = 'reference_images') {
  const node: any = { id: 'result', type: 'video', config: { model: 'fixture', generation_mode: 'text_to_video', generation_mode_manual: true }, inputs: {}, data: {} }
  const images = Array.from({ length: count }, (_, i) => ({ id: String(i), type: 'image', outputs: {}, outputUrl: 'https://example.org/' + i + '.png', status: 'success' }))
  const edges = images.map(({ id }) => ({ target: node.id, source: id, targetInput: port, sourceOutput: 'image_url' }))
  const graph = { getNodes: () => [...images, node], getEdges: () => edges }
  const resolver = createCanvasReferenceResolver({
    ...graph, ...createCanvasReferenceGraph(graph), getArkAssets: () => [],
    getModelModes: () => capabilities, resolveMentionAssets: () => ({ images: [], videos: [] }),
    getNodeVideoPoster: () => ''
  })
  const textButton = () => render({ ...resolver, node, reviewReadOnly: false }, []).children[0].children.find((button: any) => button.children === '文生视频').props
  return { node, resolver, edges, images, textButton }
}

test('an image connection disables the text button and overrides saved text mode until disconnected', () => {
  const { node, resolver, edges, images, textButton } = fixture(1)
  assert.equal(textButton().disabled, true)
  assert.equal(textButton()['aria-pressed'], false)
  assert.match(textButton().title, /断开/)
  assert.equal(resolver.isVideoGenerationModeSupported(node, 'text_to_video'), false)
  assert.equal(resolver.getVideoEffectiveMode(node), 'first_frame')
  resolver.ensureCompatibleVideoReferenceMode(node)
  assert.equal(node.config.generation_mode, 'first_frame')
  assert.equal(node.inputs.generation_mode, 'first_frame')
  assert.deepEqual(resolver.buildVideoReferencePayload(node).reference_images, [images[0].outputUrl])
  edges.length = 0
  assert.equal(textButton().disabled, false)
  node.config.generation_mode = 'text_to_video'
  node.config.generation_mode_manual = true
  assert.equal(resolver.getVideoEffectiveMode(node), 'text_to_video')
})

test('pending and legacy image connections block text even without a resolved URL', () => {
  for (const port of ['reference_images', 'image', 'images', 'image_url', 'input', '']) {
    const { node, resolver, images, textButton } = fixture(1, modes, port)
    images[0].outputUrl = ''
    images[0].status = 'uploading'
    assert.equal(textButton().disabled, true)
    assert.ok(resolver.getVideoEditConfigError(node))
    images[0].status = 'idle'
    assert.equal(textButton().disabled, true)
    assert.ok(resolver.getVideoEditConfigError(node))
  }
})

test('multiple images and mixed media prefer omni and keep all references', () => {
  for (const count of [2, 3]) {
    const { node, resolver, images } = fixture(count)
    for (const manual of [true, false]) {
      node.config.generation_mode_manual = manual
      const payload = resolver.buildVideoReferencePayload(node)
      assert.equal(payload.generation_mode, 'omni_reference')
      assert.deepEqual(payload.reference_images, images.map(image => image.outputUrl))
    }
  }
  for (const input of ['audio_url', 'video_url']) {
    const { node, resolver } = fixture(1)
    node.inputs[input] = 'https://example.org/ref'
    assert.equal(resolver.getVideoEffectiveMode(node), 'omni_reference')
  }
})

test('two frames fall back to first/last when omni is unavailable', () => {
  const { node, resolver } = fixture(2, ['text_to_video', 'first_last', 'image_to_video'])
  assert.equal(resolver.getVideoEffectiveMode(node), 'first_last')
  assert.equal(resolver.buildVideoReferencePayload(node).reference_images.length, 2)
})

test('text-only model prompts for a compatible model instead of discarding an image', () => {
  const { node, resolver, textButton } = fixture(1, ['text_to_video'])
  assert.equal(textButton().disabled, true)
  assert.match(resolver.getVideoEditConfigError(node), /更换模型/)
  assert.equal(resolver.buildVideoReferencePayload(node).reference_images.length, 1)
})

test('explicit compatible paired frames survive, incompatible frame modes cannot discard references', () => {
  const { node, resolver } = fixture(2)
  node.config.generation_mode = 'first_last'
  assert.equal(resolver.getVideoEffectiveMode(node), 'first_last')
  node.config.generation_mode = 'first_frame'
  assert.equal(resolver.getVideoEffectiveMode(node), 'omni_reference')
  assert.equal(resolver.buildVideoReferencePayload(node).reference_images.length, 2)
  const singleOnly = fixture(2, ['text_to_video', 'image_to_video'])
  assert.match(singleOnly.resolver.getVideoEditConfigError(singleOnly.node), /更换模型/)
  assert.equal(singleOnly.resolver.buildVideoReferencePayload(singleOnly.node).reference_images.length, 2)
})

test('a pending second reference is retained and blocks submission until ready', () => {
  const { node, resolver, images } = fixture(2)
  images[1].status = 'uploading'
  images[1].outputUrl = ''
  resolver.ensureCompatibleVideoReferenceMode(node)
  assert.equal(node.config.generation_mode, 'omni_reference')
  assert.match(resolver.getVideoEditConfigError(node), /等待/)
  images[1].status = 'success'
  images[1].outputUrl = 'https://example.org/ready.png'
  assert.equal(resolver.getVideoEditConfigError(node), '')
  assert.equal(resolver.buildVideoReferencePayload(node).reference_images.length, 2)
})
