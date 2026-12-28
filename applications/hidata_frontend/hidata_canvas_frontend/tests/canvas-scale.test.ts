import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const hooks = registerSourceHooks()
test.after(() => hooks.deregister())
const combined = process.env.CANVAS_COMBINED_FRONTEND
const root = combined ? pathToFileURL(combined + '/src/') : new URL('../src/', import.meta.url)
// ref and computed must share Vue's dependency tracker in each frontend.
const { ref } = await import(new URL('../node_modules/vue/index.mjs', root).href)
const model = new URL('features/canvas/model/', root)
const load = (name: string, legacy: string) => import(new URL((combined ? legacy : name) + '.ts', model).href)
const { createCanvasReferenceGraph } = await load('reference-graph', 'referenceGraph')
const { createCanvasViewportController } = await load('viewport-controller', 'viewportController')
const { createCanvasViewportPresentation } = await load('viewport-presentation', 'viewportPresentation')

const card = (id: string, x = 0) => ({
  id, type: 'image', x, y: 0, inputs: {}, outputs: {}, config: { ratio: '1:1' }, data: {} as Record<string, any>
})
const viewport = () => ({
  zoom: ref(1), panX: ref(0), panY: ref(0), canvasViewportSize: ref({ width: 800, height: 600 })
})

test('reference normalization visits each node once, preserves edge order, missing endpoints and first ID matches', () => {
  let idReads = 0
  const nodes = Array.from({ length: 1000 }, (_, i) => ({
    ...card(String(i)), get id() { idReads++; return String(i) }
  }))
  const edges = nodes.slice(1).map((_, i) => ({ source: String(i), target: String(i + 1), targetInput: 'input' }))
  edges.push({ source: 'missing', target: '2', targetInput: 'old' })
  const all = [...nodes, card('0', 9999)]
  const references = createCanvasReferenceGraph({ getNodes: () => all, getEdges: () => edges })
  const normalized = references.normalizeEdges((source: any, target: any) => source.x + ':' + target.id)
  assert.ok(idReads <= 4 * all.length, 'normalization must not scan the node list per edge')
  assert.equal(normalized[0].targetInput, '0:1')
  assert.equal(normalized[998].targetInput, '0:999')
  assert.equal(normalized[999], edges[999])
  assert.equal(edges[0]!.targetInput, 'input')
  all.shift()
  assert.equal(references.normalizeEdges((source: any) => source.x)[0].targetInput, 9999)
})

test('dragging leaves distant sizes cached, while layout, visibility, playback and ordering stay reactive', () => {
  let measured = 0
  const graph = Array.from({ length: 512 }, (_, i) => card(String(i), 4000))
  graph[0]!.x = 0
  graph[1]!.type = 'music'
  const far = graph.at(-1)!
  far.x = -1100
  far.config = { get ratio() { measured++; return '1:1' } }
  const nodes = ref(graph)
  const selectedNodeIds = ref<string[]>([])
  const playing = ref(false)
  const view = createCanvasViewportPresentation({
    ...viewport(), nodes, selectedNodeIds, isDragging: () => false, getAudioNodeState: () => ({ playing: playing.value })
  })
  const visible = () => view.visibleCanvasNodes.value.map((node: any) => node.id)
  assert.deepEqual(visible(), ['0'])
  const measuredBefore = measured
  assert.ok(measuredBefore > 0)
  const before = view.visibleCanvasNodes.value
  nodes.value[0]!.x = 67
  assert.equal(view.visibleCanvasNodes.value, before)
  assert.equal(measured, measuredBefore)
  nodes.value.at(-1)!.data.imageLayout = { width: 1200, height: 180 }
  assert.deepEqual(visible(), ['0', '511'])
  selectedNodeIds.value.push('501')
  playing.value = true
  assert.deepEqual(visible(), ['0', '1', '501', '511'])
  nodes.value[501]!.data.hiddenFromCanvas = true
  nodes.value.reverse()
  assert.deepEqual(visible(), ['511', '1', '0'])
  playing.value = false
  nodes.value.splice(0, 1, card('replacement', 12))
  assert.deepEqual(visible(), ['replacement', '0'])
  nodes.value = [card('restored')]
  assert.deepEqual(visible(), ['restored'])
  assert.equal(view.minimapModel.value.minX, -160)
})

test('fit all scans the mounted editor elements once and includes offscreen board geometry', t => {
  let queries = 0
  const stage = { left: 0, top: 0, width: 800, height: 600 }
  const editor = { left: -900, top: 0, width: 900, height: 600, right: 0, bottom: 600 }
  const nodes = ref(Array.from({ length: 200 }, (_, i) => card(String(i), i * 10)))
  const state = viewport()
  Object.assign(globalThis, { document: {
    querySelector: () => ({ getBoundingClientRect: () => stage }),
    querySelectorAll: () => {
      queries++
      return [{ dataset: { nodeId: '0' }, querySelectorAll: () => [{ getBoundingClientRect: () => editor }] }]
    }
  } })
  t.after(() => Reflect.deleteProperty(globalThis, 'document'))
  const controller = createCanvasViewportController({
    ...state, nodes, minimapModel: ref({}), isInsidePromptInput: () => false, closeContextMenu() {}
  })
  controller.fitCanvas()
  assert.equal(queries, 1)
  assert.ok(state.panX.value + editor.left * state.zoom.value >= 0)
  assert.ok(state.panX.value + (1990 + 390) * state.zoom.value <= stage.width)
})
