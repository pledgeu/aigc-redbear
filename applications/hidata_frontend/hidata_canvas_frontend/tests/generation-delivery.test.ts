import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'

const state = globalThis as any
const apiStub = `data:text/javascript,${encodeURIComponent('export const canvasApi = globalThis.__deliveryApi')}`
const authStub = `data:text/javascript,${encodeURIComponent('export const hasAuthSession = () => true')}`
state.__deliveryApi = {}
const hooks = registerSourceHooks({ '/api/canvas-api': apiStub, '/shared/api/auth': authStub })
const { createCanvasGenerationController } = await import('../src/features/canvas/model/generation-controller.ts')
test.after(() => hooks.deregister())

test('a slow workflow recovery read cannot delay a completed image task', async () => {
  const originalNow = Date.now
  const originalWindow = state.window
  const originalDocument = state.document
  let now = 0
  let polls = 0
  let recoveryReads = 0
  let releaseRecovery!: (value: any) => void
  const recovery = new Promise((resolve) => { releaseRecovery = resolve })
  const events = new EventTarget()
  state.window = {
    setTimeout: (fn: () => void) => setTimeout(fn, 1), clearTimeout,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events)
  }
  state.document = events
  Date.now = () => now
  const node = { id: 'image', type: 'image', taskId: 'task', status: 'running', data: {} }
  state.__deliveryApi.getRunNodeTask = async () => {
    now = 61_000
    polls++
    return polls === 1 ? { status: 'running', generation_stage: 'provider' }
      : { status: 'succeeded', task_id: 'task', output_url: '/result.png' }
  }
  state.__deliveryApi.getWorkflowForRecovery = () => { recoveryReads++; return recovery }
  const controller = createCanvasGenerationController({
    getNodes: () => [node], getWorkflowId: () => 'workflow'
  } as any)
  try {
    const completed = controller.waitForCanvasRunNodeTask('task')
    const result = await Promise.race([
      completed,
      new Promise<undefined>((resolve) => setTimeout(() => resolve(undefined), 100))
    ])
    assert.equal(result?.output_url, '/result.png', 'task polling waited for the unrelated workflow response')
    assert.equal(polls, 2)
    assert.equal(recoveryReads, 1)
  } finally {
    controller.disposeGenerationController()
    releaseRecovery({ nodes: [] })
    Date.now = originalNow
    state.window = originalWindow
    state.document = originalDocument
  }
})

for (const mode of ['running', 'read-errors', 'wrong-task'] as const) {
  test(`background recovery handles ${mode} without submitting another task`, async () => {
    const originalNow = Date.now
    const originalWindow = state.window
    const originalDocument = state.document
    let now = 0
    let polls = 0
    let recoveryReads = 0
    const events = new EventTarget()
    state.window = {
      setTimeout: (fn: () => void) => setTimeout(fn, 1), clearTimeout,
      addEventListener: events.addEventListener.bind(events),
      removeEventListener: events.removeEventListener.bind(events)
    }
    state.document = events
    Date.now = () => now
    const node = { id: 'image', type: 'image', taskId: 'task', status: 'running', data: {} }
    state.__deliveryApi.getRunNodeTask = async () => {
      now = 61_000
      polls++
      if (mode === 'read-errors' && polls > 1) throw new Error('Failed to fetch')
      if (polls > 5) throw new Error('recovery did not complete')
      return mode === 'wrong-task' && polls === 3
        ? { status: 'succeeded', task_id: 'task', output_url: '/current.png' }
        : { status: 'running' }
    }
    state.__deliveryApi.getWorkflowForRecovery = async () => {
      recoveryReads++
      return { id: 'workflow', nodes: [{ ...node, status: 'succeeded',
        taskId: mode === 'wrong-task' ? 'old-task' : 'task', outputUrl: '/recovered.png' }] }
    }
    const controller = createCanvasGenerationController({
      getNodes: () => [node], getWorkflowId: () => 'workflow'
    } as any)
    try {
      const result = await controller.waitForCanvasRunNodeTask('task')
      assert.equal(result.output_url, mode === 'wrong-task' ? '/current.png' : '/recovered.png')
      assert.equal(recoveryReads, 1)
    } finally {
      controller.disposeGenerationController()
      Date.now = originalNow
      state.window = originalWindow
      state.document = originalDocument
    }
  })
}
