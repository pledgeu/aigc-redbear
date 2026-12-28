import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const stub = source => 'data:text/javascript,' + encodeURIComponent(source)
const api = stub('export const canvasApi = globalThis.submissionApi')
const auth = stub('export const hasAuthSession = () => true')
globalThis.submissionApi = {}
const hooks = registerSourceHooks({
  '/api/canvas-api': api, '/api/canvasApi': api,
  '/shared/api/auth': auth, '/services/auth': auth
})
const { createCanvasGenerationController } = await import(process.env.CANVAS_RECOVERY_SOURCE
  ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/canvas/model/generationController.ts').href
  : '../src/features/canvas/model/generation-controller.ts')
const { publicGenerationError } = await import(process.env.CANVAS_RECOVERY_SOURCE
  ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/canvas/model/actionNotice.ts').href
  : '../src/features/canvas/model/action-notice.ts')
test.after(() => hooks.deregister())

const missing = () => { throw Object.assign(new Error('not yet accepted'), { status: 404 }) }
const setup = (t, stage, read = missing) => {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 500_000 })
  globalThis.window = Object.assign(new EventTarget(), { setTimeout, clearTimeout })
  globalThis.document = Object.assign(new EventTarget(), { hidden: false })
  const node = {
    id: 'v', type: 'video', status: 'running', inputs: { prompt: 'ocean' }, config: {}, outputs: {},
    data: { generationRequestKey: 'original', generationStage: stage, generationRequestedAt: Date.now() }
  }
  const reads = []
  let writes = 0, posts = 0
  Object.assign(globalThis.submissionApi, {
    getRunNodeSubmission: async key => { reads.push(key); return read() },
    runNode: async () => { posts++ }
  })
  const noop = () => {}
  const controller = createCanvasGenerationController({
    getNodes: () => [node], updateCachedPoint: noop, setWorkflowId: noop, userFacingError: publicGenerationError,
    saveLocalState: () => { writes++ }, scheduleRemoteSave: () => { writes++ },
    shouldCreateResultNode: () => false,
    applyResultToNode: (target, result) => { target.status = result.status; target.taskId = result.task_id },
    flushAutoSave: async () => {},
  })
  t.after(() => {
    controller.disposeGenerationController()
    delete globalThis.window
    delete globalThis.document
    assert.equal(posts, 0)
  })
  const advance = async ms => {
    t.mock.timers.tick(ms)
    await new Promise(resolve => setImmediate(resolve))
  }
  return { node, reads, writes: () => writes, resume: controller.resumePendingCanvasTasks, advance }
}

test('a failed video poll keeps safe input guidance on the original node without resubmission', async t => {
  const { node, resume, advance } = setup(t, 'provider')
  node.taskId = 'GT-video'
  const message = '参考图未通过内容审核，请更换参考图后重新生成。'
  const reads = []
  globalThis.submissionApi.getRunNodeTask = async taskId => {
    reads.push(taskId)
    return { task_id: taskId, status: 'failed', failure_terminal: true, error: message }
  }
  t.after(() => { delete globalThis.submissionApi.getRunNodeTask })
  const waiting = resume()
  await advance(1000)
  await waiting
  assert.deepEqual(reads, ['GT-video'])
  assert.equal(node.status, 'failed')
  assert.equal(node.error, message)
})

for (const [stage, grace] of [['waiting_for_uploads', 300_000], ['quoting', 120_000]]) {
  test(stage + ' waits for another editor without saving or repeatedly reading an unsubmitted key', async t => {
    const { node, reads, writes, resume, advance } = setup(t, stage)
    const draft = structuredClone(node)
    await resume()
    await advance(grace - 1)
    await resume()
    assert.deepEqual(reads, ['original'])
    assert.deepEqual(node, draft)
    assert.equal(writes(), 0)
    await advance(1)
    assert.deepEqual(reads, ['original', 'original'])
    assert.equal(node.status, 'failed')
    assert.equal(node.data.generationRequestKey, undefined)
    await advance(300_000)
    assert.equal(reads.length, 2)
  })
}

test('an uncertain POST uses exponential backoff, then recovers the original task', async t => {
  let accepted = false
  const { node, reads, resume, advance } = setup(t, 'submission_unknown', () => accepted
    ? { status: 'succeeded', task_id: 'GT-new', output_url: '/result.mp4' } : missing())
  await resume()
  for (const delay of [2000, 4000, 8000, 16000, 30000]) {
    const count = reads.length
    await advance(delay - 1)
    await resume()
    assert.equal(reads.length, count)
    accepted = delay === 30000
    await advance(1)
    assert.equal(reads.length, count + 1)
  }
  assert.ok(reads.every(key => key === 'original'))
  assert.equal(node.status, 'succeeded')
  assert.equal(node.taskId, 'GT-new')
})

test('a delayed 404 must never overwrite an accepted task from another tab', async t => {
  let reject
  const { node, writes, resume } = setup(t, 'waiting_for_uploads', () => new Promise((_, fail) => { reject = fail }))
  node.data.generationRequestedAt = 1
  const pending = resume()
  node.taskId = 'GT-other-tab'
  node.data.generationStage = 'queued'
  reject(Object.assign(new Error('stale'), { status: 404 }))
  await pending
  assert.equal(node.status, 'running')
  assert.equal(node.data.generationStage, 'queued')
  assert.equal(node.taskId, 'GT-other-tab')
  assert.equal(writes(), 0)
})

test('an old upload snapshot with a POST timestamp keeps checking the original key', async t => {
  const { node, reads, resume, advance } = setup(t, 'waiting_for_uploads')
  node.data.generationSubmissionStartedAt = Date.now()
  await resume()
  await advance(2000)
  assert.deepEqual(reads, ['original', 'original'])
})

test('a temporary read failure cannot advance an uploading draft to submitted', async t => {
  const { node, writes, resume, advance } = setup(t, 'waiting_for_uploads', () => {
    throw Object.assign(new Error('busy'), { status: 503 })
  })
  const draft = structuredClone(node)
  await resume()
  await advance(2000)
  assert.deepEqual(node, draft)
  assert.equal(writes(), 0)
})

test('a task recorded under a legacy alias survives a missing submission lookup', async t => {
  const { node, writes, resume } = setup(t, 'submission_unknown')
  node.data.generationRequestedAt = 1
  node.data.generation_task_id = 93
  const draft = structuredClone(node)
  await resume()
  assert.deepEqual(node, draft)
  assert.equal(writes(), 0)
})

for (const outcome of ['result', 'error']) {
  test('late ' + outcome + ' cannot replace a newer task on a legacy node without a request key', async t => {
    const { node, resume, advance, writes } = setup(t, 'provider')
    delete node.data.generationRequestKey
    node.taskId = 'GT-old'
    const read = Promise.withResolvers()
    globalThis.submissionApi.getRunNodeTask = () => read.promise
    t.after(() => { delete globalThis.submissionApi.getRunNodeTask })
    const waiting = resume()
    await advance(1000)
    node.taskId = 'GT-new'
    if (outcome === 'error') read.reject(Object.assign(new Error('gone'), { status: 404 }))
    else read.resolve({ status: 'succeeded', task_id: 'GT-old', output_url: '/old.mp4' })
    await waiting
    assert.equal(node.taskId, 'GT-new')
    assert.equal(node.status, 'running')
    assert.equal(writes(), 0)
  })
}

test('foreground recovery respects a scheduled backoff even with a known task ID', async t => {
  const { node, resume, advance } = setup(t, 'provider')
  node.taskId = 'GT-original'
  const reads = []
  globalThis.submissionApi.getRunNodeTask = async id => {
    reads.push(id)
    throw new TypeError('Failed to fetch')
  }
  t.after(() => { delete globalThis.submissionApi.getRunNodeTask })
  const waiting = resume()
  await advance(750)
  await advance(1500)
  await advance(1500)
  await waiting
  assert.equal(reads.length, 3)
  void resume()
  await advance(1000)
  assert.equal(reads.length, 3)
  await advance(1000)
  await advance(750)
  assert.deepEqual(reads, Array(4).fill('GT-original'))
})

test('wrapped fetch errors retain the request key, but rejected submissions still stop', async () => {
  const { isUncertainSubmissionError } = await import(process.env.CANVAS_RECOVERY_SOURCE
    ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/generation-task/model/taskReadError.ts').href
    : '../src/features/generation-task/model/task-read-error.ts')
  const cause = new TypeError('Failed to fetch')
  const error = new Error('无法连接服务，请确认后端已启动后重试', { cause })
  assert.equal(isUncertainSubmissionError(error), true)
  assert.equal(isUncertainSubmissionError({ cause, status: 409 }), false)
  assert.equal(isUncertainSubmissionError({ cause, status: 503, payload: { data: { submission_rejected: true } } }), false)
})

test('a task update conflict and an SDK transport error keep polling the original GT', async t => {
  const { node, resume, advance } = setup(t, 'queued')
  node.taskId = 'GT-original'
  let reads = 0
  globalThis.submissionApi.getRunNodeTask = async task_id => {
    assert.equal(task_id, 'GT-original')
    if (++reads === 1) throw Object.assign(new Error('conflict'), { status: 409 })
    if (reads === 2) throw new Error('无法连接服务', { cause: new TypeError('Failed to fetch') })
    return { task_id, status: 'succeeded', output_url: '/video.mp4' }
  }
  t.after(() => { delete globalThis.submissionApi.getRunNodeTask })
  const pending = resume()
  await advance(750)
  await advance(1500)
  assert.equal(node.status, 'running')
  await advance(1500)
  await pending
  assert.equal(reads, 3)
  assert.equal(node.status, 'succeeded')
})
