import assert from 'node:assert/strict'
import test from 'node:test'
import { registerHooks } from 'node:module'
import { createCanvasGenerationResults } from '../src/features/canvas/model/generation-result-controller.ts'

const makeNode = () => ({ id: 'n1', type: 'image', name: 'AI tool', status: 'running', inputs: { prompt: 'new prompt' }, outputs: {}, config: {}, data: { promptDraft: 'new prompt', generationPrompt: 'new prompt', serverProcessed: true, inpaint: { lockOutsideMask: true } } })

test('durable feature results keep prompts and every layer, without repeating browser pixel composition', async () => {
  const node = makeNode()
  let locks = 0, ids = 0
  const controller = createCanvasGenerationResults({ createId: () => `v${++ids}`,
    graph: { outgoingTargets: () => [], propagate() {} }, editor: { isSelected: () => false },
    lockOutsideMask() { locks++ }, saveLocalState() {} })
  const result = { status: 'succeeded', task_id: 't1', outputs: {
    images: [{ image_url: '/api/upload/content/1' }, { image_url: '/api/upload/content/2' }],
    image_tool_metadata: { model: 'wavespeed/upscaler', target_resolution: '4k' }
  } }
  await controller.applyGeneratedResultToNode(node, result)
  await controller.applyGeneratedResultToNode(node, result)
  assert.equal(locks, 0)
  assert.equal(node.data.imageGenerationVersions.length, 2)
  assert.ok(node.data.imageGenerationVersions.every(version => version.prompt === 'new prompt'))
  assert.equal(node.config.resolution, '4k')
})

test('lost feature submission is resolved by its original key and never resubmitted as generic generation', async t => {
  const calls = []
  const api = {
    getImageToolSubmission: async key => { calls.push(['lookup', key]); return { status: 'running', task_id: 'tool-task' } },
    getRunNodeTask: async id => { calls.push(['poll', id]); return { status: 'succeeded', task_id: id, output_url: '/api/upload/content/1' } },
    runNode: () => { throw new Error('must not submit a generic generation') }
  }
  globalThis.__imageToolRecoveryApi = api
  globalThis.window = { setTimeout, clearTimeout, addEventListener() {}, removeEventListener() {} }
  globalThis.document = { createElement: () => ({}), visibilityState: 'visible', addEventListener() {}, removeEventListener() {} }
  const js = source => `data:text/javascript,${encodeURIComponent(source)}`
  const hooks = registerHooks({ resolve(specifier, context, next) {
    if (specifier === 'element-plus') return { url: js('export const ElMessage = () => {}; export const ElMessageBox = {} '), shortCircuit: true }
    if (context.parentURL?.includes('/generation-controller.ts')) {
      if (specifier.endsWith('/shared/api/auth')) return { url: js('export const hasAuthSession = () => true'), shortCircuit: true }
      if (specifier.endsWith('/api/canvas-api')) return { url: js('export const canvasApi = globalThis.__imageToolRecoveryApi'), shortCircuit: true }
      if (specifier.startsWith('.')) return next(`${specifier}.ts`, context)
    }
    return next(specifier, context)
  } })
  t.after(() => { hooks.deregister(); delete globalThis.__imageToolRecoveryApi; delete globalThis.window; delete globalThis.document })
  const { createCanvasGenerationController } = await import('../src/features/canvas/model/generation-controller.ts')
  const { beginImageToolSubmission, endImageToolSubmission } = await import('../src/features/canvas/model/image-tools/submission-state.ts')
  const node = makeNode()
  Object.assign(node.data, { specializedImageTool: 'upscale', generationRequestKey: 'original-key', generationStage: 'submission_unknown', generationSubmissionStartedAt: Date.now() })
  const noop = () => {}
  let applied = 0
  const controller = createCanvasGenerationController({ getNodes: () => [node],
    updateCachedPoint: noop, setWorkflowId: noop, saveLocalState: noop, scheduleRemoteSave: noop,
    flushAutoSave: async () => {}, shouldCreateResultNode: () => false,
    applyResultToNode: async () => { applied++; node.status = 'succeeded' }, userFacingError: String })
  beginImageToolSubmission('original-key')
  await controller.resumePendingCanvasTasks()
  assert.deepEqual(calls, [])
  endImageToolSubmission('original-key')
  await controller.resumePendingCanvasTasks()
  controller.disposeGenerationController()
  assert.equal(applied, 1, JSON.stringify({ error: node.error, calls }))
  assert.deepEqual(calls, [['lookup', 'original-key'], ['poll', 'tool-task']])
  assert.equal(node.taskId, 'tool-task')
})
