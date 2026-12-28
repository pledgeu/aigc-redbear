import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'

// Local canvas drafts: record format, ownership checks and hydration of
// saved nodes, including formats written by older canvas builds.
const hooks = registerSourceHooks()
test.after(() => hooks.deregister())

const { buildCanvasDraftRecord, isLocalDraftNewerThanWorkflow, readCanvasDraft } = await import('../src/features/canvas/model/draft-journal.ts')
const { hydrateCanvasDraftNodes } = await import('../src/features/canvas/model/workflow-hydration.ts')
const { createCanvasPersistence } = await import('../src/features/canvas/model/workflow-persistence.ts')
const { nodeDefinitions } = await import('../src/features/canvas/model/generation-catalog.ts')

const STORAGE_VERSION = 2
const { persistableNode, persistedNodeInputs } = createCanvasPersistence((prompt: string) => prompt)

class MemoryStorage {
  private items = new Map<string, string>()
  get length() { return this.items.size }
  key(index: number) { return [...this.items.keys()][index] ?? null }
  getItem(key: string) { return this.items.get(key) ?? null }
  setItem(key: string, value: string) { this.items.set(key, String(value)) }
  removeItem(key: string) { this.items.delete(key) }
  clear() { this.items.clear() }
}

const session = (overrides: Record<string, unknown> = {}) => ({
  remoteCreated: true,
  clientWorkflowId: 'canvas-client',
  saveSessionId: 'save-1',
  saveSequence: 3,
  saveBaseline: { revision: 4 },
  saveDeltaSupported: true,
  saveMergeSupported: false,
  storageVersion: STORAGE_VERSION,
  userId: 7,
  workflowId: 'wf-1',
  ...overrides
})

const KEY = 'hidataai.canvas.draft.v1.7.workflow.wf-1'

test('draft record keeps the stored field layout', () => {
  const content = { title: '画布', nodes: [], edges: [], viewport: { zoom: 1, panX: 2, panY: 3 } }
  const record = buildCanvasDraftRecord(session(), content, false, 1_700)
  assert.deepEqual(Object.keys(record), [
    'remoteCreated', 'clientWorkflowId', 'saveSessionId', 'saveSequence', 'saveBaseline',
    'saveDeltaSupported', 'saveMergeSupported', 'storageVersion', 'userId', 'workflowId',
    'title', 'nodes', 'edges', 'viewport', 'cloudSynced', 'savedAt'
  ])
  assert.equal(record.cloudSynced, false)
  assert.equal(record.savedAt, 1_700)
})

test('save and restore round trip preserves node content and fills defaults', () => {
  const storage = new MemoryStorage()
  const live = [
    {
      id: 'img', type: 'image', name: '主图', x: 10.5, y: -4, status: 'succeeded',
      inputs: { prompt: '一只猫' }, outputs: { output: 'https://cdn/cat.png' },
      outputUrl: 'https://cdn/cat.png', config: { model: 'Nano Banana', ratio: '1:1' }, data: {}
    },
    {
      id: 'vid', type: 'video', name: '视频', x: 300, y: 0, status: 'idle',
      inputs: { prompt: '镜头推进' }, outputs: {}, config: { model: 'Seedance2.0', duration: 10 }, data: {}
    }
  ].map((node) => ({
    ...node,
    inputPorts: [...nodeDefinitions[node.type as 'image' | 'video'].inputs],
    outputPorts: [...nodeDefinitions[node.type as 'image' | 'video'].outputs]
  }))
  const content = { title: '往返', nodes: live.map(persistableNode), edges: [{ id: 'e', source: 'img', target: 'vid' }], viewport: { zoom: 1.2, panX: 5, panY: 6 } }
  storage.setItem(KEY, JSON.stringify(buildCanvasDraftRecord(session(), content, true, 10)))

  const saved = readCanvasDraft(storage as any, KEY, 7)
  assert.equal(saved.title, '往返')
  assert.deepEqual(saved.viewport, { zoom: 1.2, panX: 5, panY: 6 })
  const restored = hydrateCanvasDraftNodes(saved.nodes, persistedNodeInputs)
  assert.deepEqual(restored.map((node: any) => [node.id, node.type, node.name, node.x, node.y, node.status]), [
    ['img', 'image', '主图', 10.5, -4, 'succeeded'],
    ['vid', 'video', '视频', 300, 0, 'idle']
  ])
  assert.equal(restored[0].inputs.prompt, '一只猫')
  assert.equal(restored[0].outputUrl, 'https://cdn/cat.png')
  assert.equal(restored[0].config.model, 'Nano Banana', 'saved config wins over defaults')
  assert.equal(restored[0].config.ratio, '1:1')
  assert.equal(restored[0].config.resolution, '2k', 'missing settings get type defaults')
  assert.equal(restored[1].config.duration, 10)
  assert.equal(restored[1].config.resolution, '720p')
  assert.equal(restored[1].config.generate_audio, true)
  assert.deepEqual(restored[1].inputPorts, nodeDefinitions.video.inputs)
  assert.deepEqual(restored[1].outputPorts, nodeDefinitions.video.outputs)
})

test('empty and sparsely populated drafts restore with safe defaults', () => {
  assert.deepEqual(hydrateCanvasDraftNodes([], persistedNodeInputs), [])
  const [node] = hydrateCanvasDraftNodes([{ id: 'bare' } as any], persistedNodeInputs)
  assert.equal(node.type, 'text', 'unknown or missing types restore as text nodes')
  assert.equal(node.name, nodeDefinitions.text.name)
  assert.equal(node.status, 'idle')
  assert.equal(node.x, 0)
  assert.equal(node.y, 0)
  assert.deepEqual(node.outputs, {})
  assert.equal(node.config.model, '')
})

test('older draft formats keep restoring', () => {
  const [scene, music, renamed, gemini, legacyPorts] = hydrateCanvasDraftNodes([
    { id: 'scene', type: 'text', config: { output_mode: 'scene3d' } },
    { id: 'music', type: 'music', config: { model: 'doubao-tts', ttsSpeed: 1.5 } },
    { id: 'named', type: 'music', name: nodeDefinitions.music.name, data: { fileName: 'song@{x}.mp3' } },
    { id: 'gemini', type: 'text', config: { model: 'Gemini 2.5 Pro' } },
    { id: 'ports', type: 'image', input_ports: ['image_urls'], output_ports: ['output'] }
  ] as any[], persistedNodeInputs)

  assert.equal(scene.type, 'scene3d', 'text nodes in scene3d mode became dedicated 3D nodes')
  assert.equal(scene.config.model, '')
  assert.equal(scene.config.max_tokens, 32768)
  assert.equal(music.config.model, 'doubao-tts', 'a saved audio route is never replaced by another provider')
  assert.equal(music.config.speed, 1.5, 'legacy ttsSpeed migrates to speed')
  assert.notEqual(renamed.name, nodeDefinitions.music.name, 'uploaded audio is named after its file')
  assert.equal(gemini.config.model, 'Gemini 2.5 Pro', 'unavailable routes remain identifiable in history')
  assert.deepEqual(legacyPorts.inputPorts, ['image_urls'], 'snake_case ports from old builds are read')
})

test('interrupted uploads and generations are surfaced instead of spinning forever', () => {
  const [upload, uploadDone, generation, tracked] = hydrateCanvasDraftNodes([
    { id: 'u', type: 'image', status: 'uploading', data: { uploadPending: true } },
    { id: 'u2', type: 'image', status: 'uploading', data: { uploadPending: true, src: 'https://cdn/a.png' } },
    { id: 'g', type: 'image', status: 'running' },
    { id: 't', type: 'image', status: 'running', taskId: 'task-1' }
  ] as any[], persistedNodeInputs)
  assert.equal(upload.status, 'failed')
  assert.match(String(upload.error), /重新上传/)
  assert.equal(uploadDone.status, 'succeeded')
  assert.equal(uploadDone.outputUrl, 'https://cdn/a.png')
  assert.equal(generation.status, 'failed')
  assert.equal(generation.data.generationStage, 'submission_interrupted')
  assert.equal(tracked.status, 'running', 'tasks with an id are left for polling')
})

test('drafts are isolated per user and invalid copies are rejected', () => {
  const storage = new MemoryStorage()
  const write = (value: unknown) => storage.setItem(KEY, typeof value === 'string' ? value : JSON.stringify(value))
  write({ userId: 8, nodes: [] })
  assert.equal(readCanvasDraft(storage as any, KEY, 7), null, "another user's draft is never restored")
  write('{not json')
  assert.equal(readCanvasDraft(storage as any, KEY, 7), null)
  write({ userId: 7, nodes: [{ id: '' }] })
  assert.equal(readCanvasDraft(storage as any, KEY, 7), null, 'nodes without ids are rejected')
  write({ userId: 7, nodes: 'oops' })
  assert.equal(readCanvasDraft(storage as any, KEY, 7), null)
  assert.equal(readCanvasDraft(storage as any, 'missing', 7), null)

  write({ userId: 7, nodes: [{ id: 'old' }], savedAt: 1 })
  storage.setItem(`${KEY}.pending.tab-a`, JSON.stringify({ userId: 7, nodes: [{ id: 'new' }], savedAt: 2 }))
  assert.equal(readCanvasDraft(storage as any, KEY, 7).nodes[0].id, 'new', 'a newer recovery journal wins')
  storage.setItem(`${KEY}.pending.tab-b`, JSON.stringify({ userId: 8, nodes: [{ id: 'foreign' }], savedAt: 9 }))
  assert.equal(readCanvasDraft(storage as any, KEY, 7).nodes[0].id, 'new', "another user's journal is ignored")
  storage.setItem(`${KEY}.pending.tab-a`, '{broken')
  assert.equal(readCanvasDraft(storage as any, KEY, 7).nodes[0].id, 'old', 'damaged journal falls back to the primary copy')
})

test('local draft is preferred over the cloud only when it holds unsynced owned edits', () => {
  const workflow = { id: 'wf-1', update_time: '2026-01-01T00:00:00Z' }
  const current = { userId: 7, workflowId: 'wf-1', storageVersion: STORAGE_VERSION }
  assert.equal(isLocalDraftNewerThanWorkflow(null, workflow, 7, STORAGE_VERSION), false)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...current, cloudSynced: false }, workflow, 7, STORAGE_VERSION), true)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...current, cloudSynced: true }, workflow, 7, STORAGE_VERSION), false)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...current, cloudSynced: false }, workflow, 8, STORAGE_VERSION), false, 'other account')
  assert.equal(isLocalDraftNewerThanWorkflow({ ...current, cloudSynced: false }, workflow, null, STORAGE_VERSION), false, 'signed out')
  assert.equal(isLocalDraftNewerThanWorkflow({ ...current, workflowId: 'wf-2' }, workflow, 7, STORAGE_VERSION), false, 'other workflow')

  const legacy = { userId: 7, workflowId: 'wf-1', storageVersion: 1 }
  const remoteTime = Date.parse(workflow.update_time)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...legacy, savedAt: remoteTime + 1 }, workflow, 7, STORAGE_VERSION), true)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...legacy, savedAt: remoteTime }, workflow, 7, STORAGE_VERSION), false)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...legacy, savedAt: remoteTime + 1 }, { id: 'wf-1', update_time: 'bad' }, 7, STORAGE_VERSION), false)
  assert.equal(isLocalDraftNewerThanWorkflow({ ...legacy, savedAt: 0 }, workflow, 7, STORAGE_VERSION), false)
})
