import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const legacy = process.env.CANVAS_RECOVERY_SOURCE
const resolve = (dev, prod) => legacy ? pathToFileURL(legacy + '/' + prod).href : new URL('../src/features/' + dev, import.meta.url).href
const stub = source => 'data:text/javascript,' + encodeURIComponent(source)
const auth = stub('export const authFetch = (...args) => globalThis.fetchTask(...args), getCachedUser = () => ({ id: globalThis.owner })')
const review = stub("export const reviewUserId = () => ''")
const hooks = registerSourceHooks({
  '/shared/api/auth': auth, '/services/auth': auth, '/shared/api/project-review': review,
  '/services/projectReview': review, '/api/asset-library-api': stub('export const assetLibraryApi = {}')
})
const { canvasApi } = await import(resolve('canvas/api/canvas-api.ts', 'canvas/api/canvasApi.ts'))
const { pollGenerationTask, generationTaskPollDelay } = await import(resolve('generation-task/model/task-state-machine.ts', 'generation-task/model/taskStateMachine.ts'))
test.after(() => hooks.deregister())

test('workflow recovery shares pending reads only within the same owner and revision', async () => {
  globalThis.window = globalThis
  const resolvers = []
  globalThis.fetchTask = (url, init) => new Promise(resolve => {
    assert.equal(url, legacy ? '/api/canvas/workflows/12' : '/api/canvas/12')
    assert.equal(init.cache, 'no-store')
    resolvers.push(() => resolve(Response.json({ success: true, data: { id: '12', nodes: [] } })))
  })
  globalThis.owner = 1
  const first = canvasApi.getWorkflowForRecovery('12')
  assert.equal(canvasApi.getWorkflowForRecovery('12'), first)
  const newer = canvasApi.getWorkflowForRecovery('12', { fresh: true })
  globalThis.owner = 2
  const other = canvasApi.getWorkflowForRecovery('12')
  assert.equal(resolvers.length, 3)
  globalThis.owner = 1
  resolvers[0]()
  await first
  assert.equal(canvasApi.getWorkflowForRecovery('12'), newer)
  resolvers[1](); resolvers[2]()
  await Promise.all([newer, other])
  const again = canvasApi.getWorkflowForRecovery('12')
  assert.equal(resolvers.length, 4)
  resolvers[3]()
  await again
})

test('hidden tasks pause, foreground wakes once, disposal removes pending reads', async t => {
  t.mock.timers.enable({ apis: ['setTimeout', 'Date'] })
  globalThis.window = Object.assign(new EventTarget(), { setTimeout, clearTimeout })
  globalThis.document = Object.assign(new EventTarget(), { hidden: true })
  const controller = new AbortController()
  let reads = 0
  const waiting = pollGenerationTask(async () => {
    reads++
    return { status: 'running', retry_after_ms: 15000 }
  }, () => false, { signal: controller.signal })
  t.mock.timers.tick(5000)
  await Promise.resolve()
  assert.equal(reads, 0)
  document.hidden = false
  document.dispatchEvent(new Event('visibilitychange'))
  await Promise.resolve(); await Promise.resolve()
  assert.equal(reads, 1)
  assert.equal(generationTaskPollDelay({ retry_after_ms: 15000 }, 3000), 15000)
  window.dispatchEvent(new Event('focus'))
  t.mock.timers.tick(6000)
  await Promise.resolve()
  assert.equal(reads, 1)
  controller.abort()
  await assert.rejects(waiting, { name: 'AbortError' })
  t.mock.timers.tick(30000)
  assert.equal(reads, 1)
})

test('task GET propagates gateway Retry-After for JSON and HTML overload responses', async t => {
  t.mock.timers.enable({ apis: ['Date'], now: Date.UTC(2026, 0, 1) })
  globalThis.window = globalThis
  globalThis.window.location = { hostname: 'canvas.invalid' }
  t.after(() => { delete globalThis.window.location })
  for (const [status, header, body, delay] of [
    [429, '9', '{}', 9000], [503, 'Thu, 01 Jan 2026 00:00:20 GMT', 'busy', 20000],
    [429, '-3', 'busy', 0], [503, 'invalid', '{}', 0]
  ]) {
    globalThis.fetchTask = async (url, init) => {
      assert.equal(url, legacy ? '/api/canvas/workflows/run-node-tasks/GT-1' : '/api/canvas/tasks/GT-1')
      assert.equal(init.cache, 'no-store')
      return new Response(body, { status, headers: { 'Retry-After': header } })
    }
    await assert.rejects(canvasApi.getRunNodeTask('GT-1'), { status, retryAfterMs: delay })
  }
})

test('receipt recovery preserves the accepted task ID before a second GET can fail', async () => {
  globalThis.window = globalThis
  const paths = []
  globalThis.fetchTask = async (url, init) => {
    paths.push(url)
    assert.equal(init.cache, 'no-store')
    assert.equal(init.method || 'GET', 'GET')
    if (legacy) return Response.json({ success: true, data: { status: 'running', task_id: 'GT-7' } })
    if (url.startsWith('/api/generation/submissions/')) return Response.json({ task_id: 'GT-7' })
    return Response.json({}, { status: 404 })
  }
  for (const read of [canvasApi.getRunNodeSubmission, canvasApi.getImageToolSubmission]) {
    assert.deepEqual(await read('canvas-key:7'), { status: 'running', task_id: 'GT-7' })
  }
  assert.deepEqual(paths, legacy
    ? ['/api/canvas/workflows/run-node-submissions/canvas-key%3A7', '/api/ai/image/tool-tasks/canvas-key%3A7']
    : Array(2).fill('/api/generation/submissions/canvas-key%3A7'))
})
