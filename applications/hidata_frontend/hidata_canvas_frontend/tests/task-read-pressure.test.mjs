import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const stub = source => 'data:text/javascript,' + encodeURIComponent(source)
const auth = stub('export const hasAuthSession = () => true')
const api = stub('export const canvasApi = globalThis.readApi')
globalThis.readApi = {}
const hooks = registerSourceHooks({
  '/api/canvas-api': api, '/api/canvasApi': api, '/shared/api/auth': auth, '/services/auth': auth
})
const { createCanvasGenerationController } = await import(process.env.CANVAS_RECOVERY_SOURCE
  ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/canvas/model/generationController.ts').href
  : '../src/features/canvas/model/generation-controller.ts')
test.after(() => hooks.deregister())

const turn = () => new Promise(resolve => setImmediate(resolve))

function editor(t, size, read, showTaskProgress) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 500_000 })
  globalThis.window = Object.assign(new EventTarget(), { setTimeout, clearTimeout })
  globalThis.document = Object.assign(new EventTarget(), { hidden: false })
  const nodes = Array.from({ length: size }, (_, i) => ({
    id: String(i), type: i % 2 ? 'image' : 'video', status: 'running',
    inputs: {}, config: {}, outputs: {},
    data: { generationRequestKey: 'key-' + i, generationStage: 'submission_unknown', specializedImageTool: i % 2 }
  }))
  Object.assign(globalThis.readApi, { getRunNodeSubmission: read, getImageToolSubmission: read, getRunNodeTask: read })
  const noop = () => {}
  const controller = createCanvasGenerationController({
    showTaskProgress,
    getNodes: () => nodes, updateCachedPoint: noop, setWorkflowId: noop, userFacingError: String,
    saveLocalState: noop, scheduleRemoteSave: noop, shouldCreateResultNode: () => false,
    applyResultToNode: (node, result) => { node.status = result.status; node.taskId = result.task_id },
    flushAutoSave: async () => {}
  })
  t.after(() => {
    controller.disposeGenerationController()
    delete globalThis.window
    delete globalThis.document
  })
  return { ...controller, nodes }
}

test('mixed receipt and task reads are bounded and drain without starving either queue', async t => {
  const seen = new Set()
  let active = 0, peak = 0
  const { nodes, resumePendingCanvasTasks } = editor(t, 500, async key => {
    seen.add(key)
    peak = Math.max(peak, ++active)
    await turn()
    active--
    return { status: 'succeeded', task_id: key, output_url: '/result' }
  })
  nodes.forEach((node, i) => { if (i % 3 === 0) node.taskId = 'GT-' + i })
  const waiting = resumePendingCanvasTasks()
  t.mock.timers.tick(750)
  await waiting
  t.diagnostic(JSON.stringify({ peak, reads: seen.size }))
  assert.equal(seen.size, 500)
  assert.equal(nodes.filter(node => node.status === 'succeeded').length, 500)
  assert.equal(peak, 4)
})

test('429 pauses pending reads across focus events, disposal drops the queue', async t => {
  let calls = 0
  const { resumePendingCanvasTasks, disposeGenerationController } = editor(t, 40, async () => {
    calls++
    throw Object.assign(new Error('busy'), { status: 429, retryAfterMs: 15_000 })
  })
  const waiting = resumePendingCanvasTasks()
  await turn()
  window.dispatchEvent(new Event('focus'))
  t.mock.timers.tick(14_999)
  await turn()
  assert.equal(calls, 4)
  t.mock.timers.tick(1)
  await turn()
  assert.equal(calls, 8)
  disposeGenerationController()
  await waiting
  t.mock.timers.tick(60_000)
  assert.equal(calls, 8)
})

test('one minute of queue and progress ticks renders without touching the draft', async t => {
  const updates = []
  let reads = 0
  const { nodes, resumePendingCanvasTasks } = editor(t, 1, async task_id => ++reads <= 60
    ? { status: 'running', task_id, queue_wait_seconds: reads, progress: reads, generation_stage: 'queued' }
    : { status: 'succeeded', task_id, output_url: '/result.mp4' },
  (_node, value) => updates.push(value))
  nodes[0].taskId = 'GT-1'
  nodes[0].data.generationStage = 'queued'
  const before = structuredClone(nodes)
  const pending = resumePendingCanvasTasks()
  for (let i = 1; i <= 60; i++) {
    t.mock.timers.tick(1000)
    await turn()
    assert.deepEqual(nodes, before)
    assert.deepEqual(updates.at(-1), { taskId: 'GT-1', stage: 'queued', progress: i, waitSeconds: i })
  }
  t.mock.timers.tick(1000)
  await pending
  assert.equal(nodes[0].status, 'succeeded')
  assert.equal(updates.at(-1), undefined)
})
