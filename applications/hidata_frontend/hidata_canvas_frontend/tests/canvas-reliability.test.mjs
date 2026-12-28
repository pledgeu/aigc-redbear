import test from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const combined = process.env.CANVAS_COMBINED_FRONTEND
const src = combined ? pathToFileURL(combined + '/src/') : new URL('../src/', import.meta.url)
const load = (dev, prod) => import(new URL('features/canvas/model/' + (combined ? prod : dev) + '.ts', src).href)
const stub = code => 'data:text/javascript,' + encodeURIComponent(code)
const api = globalThis.canvasTestApi = {}
const hooks = registerSourceHooks({
  '/api/canvas-api': stub('export const canvasApi = globalThis.canvasTestApi'),
  '/api/canvasApi': stub('export const canvasApi = globalThis.canvasTestApi'),
  '/services/projectReview': stub('export const isProjectReadOnly = () => false, isProjectViewer = () => false, reviewUserId = () => "", reviewReadPath = () => false'),
  '/services/creditRecharge': stub('export const CREDIT_RECHARGE_ROUTE = "", showInsufficientCreditNotice = () => {}')
})
const sdk = registerHooks({
  resolve(name, context, next) {
    if (name === '@/shared/config/runtime') return { shortCircuit: true, url: stub('export const guestPreviewEnabled = false') }
    if (name !== '@hidata/frontend-sdk/auth') return next(name, context)
    return { shortCircuit: true, url: stub(`
      export const createAuthClient = () => ({ fetch: () => globalThis.readSession() })
      export const clearLegacyAuthTokens = () => {}
      export const readStoredAuthUser = () => JSON.parse(localStorage.getItem('user') || 'null')
      export const writeStoredAuthUser = user => localStorage.setItem('user', JSON.stringify(user))
      export const clearStoredAuthUser = () => localStorage.removeItem('user')
    `) }
  }
})
test.after(() => { sdk.deregister(); hooks.deregister() })
const auth = await import(new URL(combined ? 'services/auth.ts' : 'shared/api/auth.ts', src).href)
const { fingerprintGraph, hasJournalConflict, preferJournalDraft } = await load('save-merge', 'saveMerge')
const { restoreHistoryNodes } = await load('canvas-history', 'canvasHistory')
const { createCanvasGenerationController } = await load('generation-controller', 'generationController')
const { createCanvasImageQueue } = await load('canvas-image-queue', 'canvasImageQueue')
const { createCanvasViewportPresentation } = await load('viewport-presentation', 'viewportPresentation')
const { ref } = await import(new URL('../node_modules/vue/index.mjs', src).href)

test.beforeEach(() => {
  const values = new Map()
  globalThis.localStorage = { getItem: k => values.get(k), setItem: (k, v) => values.set(k, v), removeItem: k => values.delete(k) }
  globalThis.window = Object.assign(new EventTarget(), { setTimeout, clearTimeout, location: { origin: 'https://canvas.invalid' } })
  globalThis.document = Object.assign(new EventTarget(), { hidden: false })
  auth.clearAuthSession()
  auth.saveAuthSession({ id: 3 })
})
const node = (id, prompt = 'initial', x = 0) => ({
  id, type: 'image', status: 'idle', x, y: 0, config: {}, inputs: { prompt }, outputs: {}, data: { promptDraft: prompt }
})
const graph = { title: 'draft', nodes: [node('a'), node('b')], edges: [], viewport: { zoom: 1, panX: 0, panY: 0 } }
const base = await fingerprintGraph(graph, { revision: 7 })
const draft = async change => {
  const updated = { ...graph, ...change }
  return { graph: updated, base, fingerprint: await fingerprintGraph(updated) }
}

test('offline same-revision conflict requires a choice and retains unrelated edits', async () => {
  const left = await draft({ nodes: [node('a', 'first'), node('b')] })
  const right = await draft({ nodes: [node('a', 'second', 30), node('b', 'independent')] })
  const unrelated = await draft({ nodes: [node('a', 'initial', 20), node('b', 'another')] })
  assert.equal(hasJournalConflict([left, unrelated]), false)
  assert.equal(hasJournalConflict([left, structuredClone(left)]), false)
  assert.equal(hasJournalConflict([left, right]), true)
  assert.equal(hasJournalConflict([await draft({ title: 'A' }), await draft({ title: 'B' })]), true)
  const resolved = preferJournalDraft(left, right.graph)
  assert.deepEqual(resolved.nodes.map(n => n.inputs.prompt), ['first', 'independent'])
  assert.equal(resolved.nodes[0].x, 30)
  assert.equal(right.graph.nodes[0].inputs.prompt, 'second')
})

test('an edge edit against a deleted endpoint is retained when explicitly chosen', async () => {
  const absent = await draft({ nodes: [node('a')] })
  const edge = { id: 'e', source: 'a', target: 'b' }
  const connected = await draft({ edges: [edge] })
  assert.equal(hasJournalConflict([absent, connected]), true)
  assert.deepEqual(preferJournalDraft(connected, absent.graph).edges, [edge])
  assert.deepEqual(preferJournalDraft(absent, connected.graph).edges, [])
})

const running = () => ({ ...node('a'), status: 'running', taskId: 'GT-one', data: { generationRequestKey: 'key' } })
test('undo never lends an active receipt to a changed task, request key, node or terminal state', () => {
  for (const change of [{ taskId: 'GT-other' }, { data: { generationRequestKey: 'new' } }, { id: 'other' }, { status: 'succeeded' }]) {
    const live = running()
    const restored = restoreHistoryNodes([live], [{ ...running(), ...change }])
    assert.notEqual(restored[0], live)
    assert.deepEqual(live, running())
  }
  assert.deepEqual(restoreHistoryNodes([running()], []), [])
})

for (const hint of [{ generation_stage: 'reconciliation_required' }, { reconciliation_manual_required: true, retry_after_ms: 100 }]) {
  test('undo during manual review keeps the receipt, respects the cooldown and avoids full workflow reads ' + JSON.stringify(hint), async t => {
    t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
    Object.assign(window, { setTimeout, clearTimeout })
    let live = [running()]
    const events = []
    let polls = 0
    let workflowReads = 0
    api.getRunNodeTask = async taskId => {
      assert.equal(taskId, 'GT-one')
      return ++polls < 3 ? { status: 'running', ...hint } : { status: 'succeeded', task_id: taskId, output_url: '/result.png' }
    }
    api.getWorkflowForRecovery = async () => { workflowReads++; return {} }
    const controller = createCanvasGenerationController({
      getNodes: () => live, getWorkflowId: () => 'workflow',
      showTaskProgress: (_, progress) => events.push(progress?.stage),
      shouldCreateResultNode: () => false,
      applyResultToNode: (node, result) => Object.assign(node, { outputUrl: result.output_url, status: result.status }),
      saveLocalState() {}, flushAutoSave: async () => {}
    })
    t.after(() => controller.disposeGenerationController())
    const tick = async ms => { t.mock.timers.tick(ms); await new Promise(resolve => setImmediate(resolve)) }
    const done = controller.resumePendingCanvasTasks()
    await tick(750)
    assert.equal(events[0], 'reconciliation_required')
    live = restoreHistoryNodes(live, [{ ...running(), x: 120 }])
    window.dispatchEvent(new Event('focus'))
    controller.resumePendingCanvasTasks()
    await tick(59_999)
    assert.equal(polls, 1)
    await tick(1)
    assert.equal(polls, 2)
    await tick(60_000)
    await done
    assert.equal(workflowReads, 0)
    assert.equal(live[0].x, 120)
    assert.equal(live[0].outputUrl, '/result.png')
    assert.equal(live[0].status, 'succeeded')
  })
}

test('large overview only simplifies unselected idle cards and preserves their geometry', () => {
  const nodes = ref(Array.from({ length: 500 }, (_, i) => node(String(i), '', i * 5)))
  const selectedNodeIds = ref(['0'])
  const zoom = ref(.12)
  const view = createCanvasViewportPresentation({ nodes, zoom, selectedNodeIds,
    canvasViewportSize: ref({ width: 1440, height: 950 }), panX: ref(0), panY: ref(0),
    isDragging: () => false, getAudioNodeState: () => ({ playing: false }) })
  assert.equal(view.visibleCanvasNodes.value.length, 500)
  assert.equal(view.canSimplifyNode(nodes.value[0]), false)
  assert.equal(view.canSimplifyNode(nodes.value[1]), true)
  assert.deepEqual(view.overviewNodeSize(nodes.value[1]), view.getMediaNodeShellStyle(nodes.value[1]))
  nodes.value[1].status = 'running'
  assert.equal(view.canSimplifyNode(nodes.value[1]), false)
  zoom.value = .7
  assert.equal(view.canSimplifyNode(nodes.value[2]), false)
})

test('120 images share a bounded first-load and fallback queue, releasing slots on cancel or timeout', t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  Object.assign(window, { setTimeout, clearTimeout })
  const images = Array.from({ length: 120 }, () => ({ isConnected: true, src: '', removeAttribute() { this.src = '' } }))
  const queue = createCanvasImageQueue(async () => {})
  images.forEach((image, i) => queue.load(image, 'thumbnail-' + i))
  assert.equal(images.filter(i => i.src).length, 8)
  queue.cancel(images[8])
  queue.cancel(images[0])
  assert.equal(images[9].src, 'thumbnail-9')
  queue.load(images[0], 'original-0')
  t.mock.timers.tick(30_000)
  assert.equal(images[0].src, '')
  assert.equal(images[10].src, 'thumbnail-10')
  queue.dispose()
  assert.equal(images.filter(i => i.src).length, 0)
})

test('overloaded media does not trigger original downloads or session probes', async t => {
  t.mock.method(performance, 'getEntriesByName', src => [{ responseStatus: Number(src) }])
  let checks = 0
  const queue = createCanvasImageQueue(async () => { checks++ })
  assert.equal(queue.retry('404', true), 'original')
  for (const status of ['503', '429', '0']) assert.equal(queue.retry(status, true), 'stop')
  assert.equal(queue.retry('503', false), 'stop')
  assert.equal(checks, 0)
  assert.equal(queue.retry('401', true), 'verify')
  await Promise.all(Array.from({ length: 120 }, queue.verifySession))
  await queue.verifySession()
  assert.equal(checks, 1)
  const unknown = createCanvasImageQueue(async () => {})
  const fallback = Array.from({ length: 120 }, () => unknown.retry('0', true))
  assert.equal(fallback.filter(action => action === 'original').length, 3)
})

test('forced user verification shares one request and a late response cannot revive the prior session', async () => {
  const pending = []
  globalThis.readSession = () => new Promise(resolve => pending.push(id => resolve(Response.json({ code: 200, data: { id } }))))
  const check = () => auth.ensureAuthSession({ verify: true })
  const first = Promise.allSettled(Array.from({ length: 120 }, check))
  assert.equal(pending.length, 1)
  auth.clearAuthSession()
  auth.saveAuthSession({ id: 4 })
  const next = check()
  assert.equal(pending.length, 2)
  pending[0](3)
  const results = await first
  assert.ok(results.every(item => item.status === 'rejected'))
  assert.equal(auth.getCachedUser().id, 4)
  const joined = check()
  assert.equal(pending.length, 2)
  pending[1](4)
  assert.equal((await next).id, 4)
  assert.equal((await joined).id, 4)
})

test('foreground recovery after 503 or timeout is throttled and cannot reload an unmounted card', t => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'] })
  Object.assign(window, { setTimeout, clearTimeout })
  t.mock.method(performance, 'getEntriesByName', () => [{ responseStatus: 503 }])
  const queue = createCanvasImageQueue(async () => {})
  const image = () => ({ isConnected: true, src: '', dataset: {}, removeAttribute() { this.src = '' } })
  const active = image(), removed = image()
  queue.retry('a', true)
  queue.defer(active, 'a')
  queue.defer(removed, 'b')
  queue.resume()
  queue.resume()
  queue.cancel(removed)
  t.mock.timers.tick(9_999)
  assert.equal(active.src, '')
  t.mock.timers.tick(1)
  assert.equal(active.src, 'a')
  assert.equal(removed.src, '')
  t.mock.timers.tick(30_000)
  assert.equal(active.src, '')
  queue.resume()
  assert.equal(active.src, 'a')
  queue.dispose()
})
