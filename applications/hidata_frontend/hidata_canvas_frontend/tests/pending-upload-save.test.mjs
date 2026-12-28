import test from 'node:test'
import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const vue = import.meta.resolve('vue')
const deps = registerHooks({
  resolve(name, context, next) {
    return name === 'vue' ? { url: vue, shortCircuit: true } : next(name, context)
  }
})
const hooks = registerSourceHooks()
test.after(() => { hooks.deregister(); deps.deregister() })
const load = (dev, legacy) => import(process.env.CANVAS_RECOVERY_SOURCE
  ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/canvas/model/' + legacy + '.ts').href
  : '../src/features/canvas/model/' + dev + '.ts')
const { createCanvasPersistence } = await load('workflow-persistence', 'workflowPersistence')
const { hydrateCanvasWorkflowNodes } = await load('workflow-hydration', 'workflowHydration')
const { mergeSaveGraphs, reconcileLiveCanvasNodes, fingerprintGraph } = await load('save-merge', 'saveMerge')
const { createCanvasAutoSave } = await load('auto-save-controller', 'autoSaveController')
const { persistedNodeInputs, persistableNode } = createCanvasPersistence(value => value)
const hydrate = raw => hydrateCanvasWorkflowNodes(raw, persistedNodeInputs)
const noop = () => {}

async function savePendingUpload(status, editDuringSave = noop) {
  let nodes = hydrate([
    { id: 'v', type: 'video', status: 'failed', error: 'rejected', data: { generationStage: 'submission_rejected' } },
    { id: 'u', type: 'video', status, data: { uploadRecoveryId: 'up-1', uploadPending: true } }
  ])
  const upload = nodes[1]
  upload.data.src = upload.outputUrl = 'blob:preview'
  upload.taskId = undefined
  upload.outputText = undefined
  // Newly created nodes insert extra keys before some hydration defaults.
  upload.config = { ark_portrait_mode: 'none', ...upload.config }
  const content = () => JSON.stringify({
    title: 'canvas', nodes: nodes.map(persistableNode), edges: [], viewport: { zoom: 1, panX: 0, panY: 0 }
  })
  const sent = []
  const save = createCanvasAutoSave({
    readOnly: false, hasAuthSession: () => true, isOnline: () => true,
    timers: { set: () => 0, clear: noop },
    draft: { save: () => true, owns: () => true, key: () => '', remove: noop },
    workflow: {
      isEmpty: () => false, content, capture: () => ({ content: content(), payload: JSON.parse(content()) }),
      save: async payload => {
        sent.push(payload.nodes[1])
        assert.ok(sent.length <= 2, 'repeated write without an edit')
        if (sent.length === 1) editDuringSave(upload)
        return payload
      },
      acceptIdentity: noop,
      reconcile: async (response, captured) => {
        const remote = { ...response, nodes: hydrate(response.nodes).map(persistableNode) }
        const local = JSON.parse(content())
        const merged = mergeSaveGraphs(local, remote,
          await fingerprintGraph(JSON.parse(captured.content)), await fingerprintGraph(local))
        nodes = reconcileLiveCanvasNodes(nodes, local.nodes, merged.nodes, n => hydrate([n])[0])
        return JSON.stringify(remote)
      }
    }
  })
  save.initialize(true, '')
  await save.flush()
  await save.flush()
  assert.ok(save.isContentSynced(content()))
  assert.equal(nodes[1], upload)
  assert.equal(upload.data.src, 'blob:preview')
  assert.equal(upload.taskId, undefined)
  assert.ok(!JSON.stringify(sent).includes('blob:'))
  return sent
}

for (const status of ['uploading', 'failed']) {
  test(status + ' upload alongside a rejected generation saves only once', async () => {
    assert.equal((await savePendingUpload(status)).length, 1)
  })
}

test('an edit made during the first write triggers a second save of the changed node', async () => {
  const sent = await savePendingUpload('uploading', node => { node.x = 57 })
  assert.deepEqual(sent.map(node => node.x), [0, 57])
})

test('a replacement upload during a save persists its new recovery identity', async () => {
  const sent = await savePendingUpload('uploading', node => { node.data.uploadRecoveryId = 'up-2' })
  assert.deepEqual(sent.map(node => node.data.uploadRecoveryId), ['up-1', 'up-2'])
})

test('500 connected image nodes survive cloud and draft hydration without growing', async () => {
  const { hydrateCanvasDraftNodes } = await load('workflow-hydration', 'workflowHydration')
  const initial = Array.from({ length: 500 }, (_, i) => ({
    id: 'n' + i, type: 'image', status: 'idle', inputs: { prompt: 'ocean' },
    config: { model: 'Image2.5', resolution: '2k', ratio: '1:1', imageEditMode: 'generate' }
  }))
  initial[0].config = { ...initial[0].config, duration: 7, speed: 1.25, resolution: '',
    ark_virtual_human_asset_ids: ['v1'], ark_portrait_mode: 'custom' }
  initial[2].config = { ...initial[2].config, speed: 1, volume: 1, pitch: 0, ttsSpeed: 2, ttsVolume: 2, ttsPitch: 2 }
  const saved = hydrate(initial).map(persistableNode)
  const draft = hydrateCanvasDraftNodes(structuredClone(saved), persistedNodeInputs).map(persistableNode)
  assert.deepEqual(draft, saved)
  assert.deepEqual(hydrate(draft).map(persistableNode), saved)
  for (const [key, value] of Object.entries(initial[0].config)) assert.deepEqual(saved[0].config[key], value)
  for (const [key, value] of Object.entries(initial[2].config)) assert.deepEqual(saved[2].config[key], value)
  assert.equal(saved[1].config.ttsSpeed, undefined)
  assert.equal(saved[1].config.ark_portrait_mode, undefined)
  const edges = saved.slice(1).map((node, i) => ({ id: String(i), source: saved[i].id, target: node.id,
    sourceOutput: 'image_url', targetInput: 'reference_images' }))
  let values = 0
  JSON.stringify({ nodes: draft, edges }, (_key, item) => {
    if (item !== undefined) values++
    return item
  })
  assert.ok(values < 20_000, 'fits the old JSON budget as well')
})

for (const status of [413, 422]) {
  test('save ' + status + ' keeps a draft, stops retries, and permits corrected content', async () => {
    const sent = []
    const local = status === 422
    const timers = new Map()
    let title = 'rejected'
    const save = createCanvasAutoSave({
      readOnly: false, hasAuthSession: () => true, isOnline: () => true,
      draft: { save: () => local, owns: () => true, key: () => '', remove: noop },
      timers: {
        set: (fn, delay) => { timers.set(delay, fn); return delay },
        clear: id => timers.delete(id)
      },
      workflow: {
        isEmpty: () => false, content: () => title, capture: () => ({ content: title, payload: { title } }),
        save: async payload => {
          sent.push(payload.title)
          if (payload.title === 'rejected') throw Object.assign(new Error('rejected'), { status })
          return payload
        },
        acceptIdentity: noop, reconcile: noop
      }
    })
    save.initialize(true, '')
    await assert.rejects(save.flush(), { status })
    assert.equal(timers.size, 0)
    assert.equal(save.status.value, 'error')
    assert.match(save.rejectedNotice.value, local ? /已保留本机草稿/ : /都未保存/)
    await assert.rejects(save.flush(), { status })
    await assert.rejects(save.flushForNavigation(), { status })
    assert.equal(timers.size, 0)
    assert.deepEqual(sent, ['rejected'])
    title = 'corrected'
    await save.flush()
    assert.deepEqual(sent, ['rejected', 'corrected'])
    assert.equal(save.rejectedNotice.value, '')
    assert.equal(save.status.value, 'saved')
  })
}
