import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const combined = process.env.CANVAS_RECOVERY_SOURCE
const source = (dev, deployed) => combined
  ? pathToFileURL(combined + '/canvas/' + deployed + '.ts').href
  : new URL('../src/features/canvas/' + dev + '.ts', import.meta.url).href
const stub = code => 'data:text/javascript,' + encodeURIComponent(code)
const auth = stub('export const authFetch = (...args) => globalThis.fetchCanvas(...args), getCachedUser = () => ({ id: 1 })')
const review = stub("export const reviewUserId = () => ''")
const hooks = registerSourceHooks({
  '/shared/api/auth': auth, '/services/auth': auth, '/shared/api/project-review': review,
  '/services/projectReview': review, '/api/asset-library-api': stub('export const assetLibraryApi = {}')
})
globalThis.window = globalThis
const { canvasApi } = await import(source('api/canvas-api', 'api/canvasApi'))
const { fingerprintGraph } = await import(source('model/save-merge', 'model/saveMerge'))
const { readDraftJournal } = await import(source('model/draft-journal', 'model/draftJournal'))
test.after(() => hooks.deregister())

const endpoint = combined ? '/api/canvas/workflows' : '/api/canvas'
const graph = { title: 'first', nodes: [], edges: [], viewport: { zoom: 1, panX: 0, panY: 0 } }
const ok = data => Response.json({ code: 200, success: true, data })

test('background reads do not authorize writing over a newer document', async () => {
  const loaded = { ...graph, id: '42', revision: 4 }
  let current = loaded
  const writes = []
  globalThis.fetchCanvas = async (url, init) => {
    if (init.method === 'POST') {
      assert.equal(url, endpoint)
      writes.push(JSON.parse(init.body))
      return ok({ ...current, revision: 6 })
    }
    assert.equal(url, endpoint + '/42')
    return ok(current)
  }
  const original = await canvasApi.getWorkflow('42')
  current = { ...loaded, title: 'other tab', revision: 5 }
  await canvasApi.getWorkflowForRecovery('42')
  canvasApi.prefetchWorkflow('42')
  await new Promise(resolve => setImmediate(resolve))
  const guard = { epoch: '0', title_token: 'token', nodes: {} }
  const payload = { ...graph, id: original.id, title: 'edited', save_guard: guard, save_session_id: 'tab-one', save_sequence: 3 }
  if (!combined) payload.revision = original.revision
  await canvasApi.saveWorkflow(payload)
  assert.equal(writes.length, 1)
  if (combined) {
    assert.deepEqual(writes[0], payload)
  } else {
    assert.equal(writes[0].revision, 4)
    assert.equal(writes[0].save_guard, undefined)
  }
})

test('an unexpected workflow receipt never acknowledges the pending graph', async () => {
  globalThis.fetchCanvas = async () => ok({ ...graph, id: '44', revision: 7 })
  await assert.rejects(canvasApi.saveWorkflow({ ...graph, id: '43', revision: 6 }), { status: 502 })
})

test('recovery skips mismatched graph IDs and malformed node IDs without deleting them', () => {
  const entries = new Map()
  const storage = {
    get length() { return entries.size },
    key: index => [...entries.keys()][index],
    getItem: key => entries.get(key)
  }
  const valid = { userId: 1, workflowId: '42', nodes: [{ id: 'node1' }] }
  entries.set('key.pending.a', JSON.stringify(valid))
  entries.set('key.pending.b', JSON.stringify({ ...valid, workflowId: '43' }))
  entries.set('key.pending.c', JSON.stringify({ ...valid, nodes: [{ id: '' }] }))
  entries.set('key.pending.d', JSON.stringify({ ...valid, nodes: [{ id: 'repeated' }, { id: 'repeated' }] }))
  assert.deepEqual(readDraftJournal(storage, 'key', 1, '42').map(entry => entry.key), ['key.pending.a'])
  assert.equal(entries.size, 4)
})

if (!combined) {
  test('a restored canonical baseline carries only the version it actually read', async () => {
    const baseline = await fingerprintGraph(graph, { revision: 8 })
    assert.equal(baseline.revision, 8)
    assert.equal((await fingerprintGraph(graph)).revision, undefined)
  })
}

test('large saves preserve canonical SHA-256s and bound pending crypto work', async t => {
  const digest = crypto.subtle.digest.bind(crypto.subtle)
  let peak = 0, active = 0
  t.mock.method(crypto.subtle, 'digest', (...args) => {
    peak = Math.max(peak, ++active)
    return digest(...args).finally(() => active--)
  })
  const nodes = Array.from({ length: 500 }, (_, i) => ({
    id: 'node' + i, type: 'text', x: i, y: i, inputs: { prompt: 'text' + i },
    data: { promptDraft: 'text' + i }, config: { model: 'a' }
  }))
  const edges = nodes.slice(1).map((_, i) => ({ id: 'edge' + i, source: 'node' + i, target: 'node' + (i + 1) }))
  const pending = fingerprintGraph({ ...graph, title: 'bench', nodes, edges })
  edges[498].target = 'node0'
  const result = await pending
  const hash = await digest('SHA-256', new TextEncoder().encode(JSON.stringify(result)))
  // Computed with the unbatched algorithm at cd884480 for these exact inputs.
  assert.equal(Buffer.from(hash).toString('hex'), '1ebd621e0fd90337b63c34858636c6d68224a45c0a6a69b909e577d765c196a5')
  assert.ok(peak <= 192, 'unbounded SHA-256 fanout: ' + peak)
})

if (!combined) {
  const { hasCanvasWriteConflict, mergeSaveGraphs } = await import(source('model/save-merge'))
  const { canvasBaselineGuardFields } = await import(source('model/canvas-session-state'))
  const textNode = { id: 'n', type: 'text', x: 1, y: 1, inputs: { prompt: 'original' }, data: {} }
  const job = { id: 't', type: 'image', x: 2, y: 2, status: 'running', taskId: 'GT-1' }
  const base = { ...graph, nodes: [textNode, job] }
  const remoteResult = { ...job, status: 'succeeded', outputUrl: '/api/upload/content/1' }
  const cloud = { ...base, nodes: [textNode, remoteResult] }
  const localResult = { ...remoteResult, data: { generationProgress: 100 } }

  test('a terminal task update rebases an independent edit against the new revision', async () => {
    const original = await fingerprintGraph(base, { revision: 1 })
    const remote = await fingerprintGraph(cloud, { revision: 2 })
    const local = { ...base, nodes: [{ ...textNode, inputs: { prompt: 'edited' } }, localResult] }
    const current = await fingerprintGraph(local)
    assert.equal(hasCanvasWriteConflict(original, current, remote, local, cloud), false)
    const merged = mergeSaveGraphs(local, cloud, original, current)
    assert.equal(merged.nodes[0].inputs.prompt, 'edited')
    assert.equal(merged.nodes[1].outputUrl, remoteResult.outputUrl)
    const writes = []
    globalThis.fetchCanvas = async (url, init) => {
      if (!init.body) return ok({ ...cloud, id: '12', revision: 2 })
      const payload = JSON.parse(init.body)
      writes.push(payload)
      if (payload.revision !== 2) return Response.json({ code: 409 }, { status: 409 })
      return ok({ ...payload, revision: 3 })
    }
    await assert.rejects(canvasApi.saveWorkflow({ ...local, id: '12', ...canvasBaselineGuardFields(original) }), { status: 409 })
    const latest = await canvasApi.getWorkflowForRecovery('12', { fresh: true })
    const saved = await canvasApi.saveWorkflow({ ...merged, id: '12', ...canvasBaselineGuardFields(await fingerprintGraph(latest, latest)) })
    assert.deepEqual(writes.map(write => write.revision), [1, 2])
    assert.equal(saved.revision, 3)
  })

  test('different task IDs, deleted nodes and overlapping prompts require confirmation', async () => {
    const original = await fingerprintGraph(base, { revision: 1 })
    const conflict = async (local, other) => hasCanvasWriteConflict(
      original, await fingerprintGraph(local), await fingerprintGraph(other), local, other
    )
    assert.equal(await conflict({ ...base, nodes: [textNode, { ...localResult, taskId: 'GT-other' }] }, cloud), true)
    assert.equal(await conflict({ ...base, nodes: [textNode] }, cloud), true)
    const edit = prompt => ({ ...base, nodes: [{ ...textNode, inputs: { prompt } }, job] })
    assert.equal(await conflict(edit('one'), edit('two')), true)
    assert.equal(await conflict(edit('one'), edit('one')), false)
    assert.equal(await conflict(edit('one'), { ...base, nodes: [{ ...textNode, x: 88 }, job] }), false)
  })
}

test('a lost dispatch response is never replayed by the API client', async () => {
  let posts = 0
  const offline = new Error('无法连接服务', { cause: new TypeError('Failed to fetch') })
  globalThis.fetchCanvas = async (url, init) => {
    assert.equal(url, endpoint + '/run-node')
    assert.equal(init.headers['Idempotency-Key'], 'canvas-first')
    posts++
    throw offline
  }
  await assert.rejects(canvasApi.runNode({ ...graph, id: '21', revision: 1 }, 'canvas-first'), offline)
  assert.equal(posts, 1)
})

for (const status of [413, 422]) {
  test('HTML ' + status + ' on a document save keeps the permanent HTTP status', async () => {
    let posts = 0
    globalThis.fetchCanvas = async () => {
      posts++
      return new Response('<html>rejected</html>', { status })
    }
    await assert.rejects(canvasApi.saveWorkflow({ ...graph, id: '21', revision: 1 }), { status })
    assert.equal(posts, 1)
  })
}

test('same-request receipts survive concurrent edits and a lost POST response', async () => {
  const { mergeSaveGraphs, hasCanvasWriteConflict } = await import(source('model/save-merge', 'model/saveMerge'))
  const node = { id: 'n', type: 'image', x: 2, status: 'idle', inputs: { prompt: 'before' } }
  const base = await fingerprintGraph({ ...graph, nodes: [node] })
  const local = { ...graph, nodes: [{ ...node, x: 21, status: 'running',
    data: { generationRequestKey: 'same', generationStage: 'submission_unknown' } }] }
  const current = await fingerprintGraph(local)
  for (const status of ['running', 'succeeded', 'failed']) {
    const accepted = { ...node, taskId: 'GT-one', status, data: { generationRequestKey: 'same' } }
    if (status === 'succeeded') accepted.outputUrl = '/api/upload/content/7'
    const remote = { ...graph, nodes: [accepted] }
    if (hasCanvasWriteConflict) {
      assert.equal(hasCanvasWriteConflict(base, current, await fingerprintGraph(remote), local, remote), false)
    }
    const [merged] = mergeSaveGraphs(local, remote, base, current).nodes
    assert.equal(merged.taskId, 'GT-one')
    assert.equal(merged.status, status)
    assert.equal(merged.outputUrl, accepted.outputUrl)
    assert.equal(merged.x, 21)
    for (const different of [
      { ...accepted, data: { generationRequestKey: 'different' } },
      { ...accepted, data: {} }
    ]) {
      const other = { ...graph, nodes: [different] }
      if (hasCanvasWriteConflict) {
        assert.equal(hasCanvasWriteConflict(base, current, await fingerprintGraph(other), local, other), true)
      }
      assert.equal(mergeSaveGraphs(local, other, base, current).nodes[0].taskId, undefined)
    }
  }
})

if (!combined) {
  test('canvas value budgets count the normalized document and scale with graph size', async () => {
    let posts = 0
    globalThis.fetchCanvas = async (_url, init) => {
      posts++
      return ok({ ...JSON.parse(init.body), revision: 2 })
    }
    for (const [count, limit] of [[20, 20_000], [220, 28_160], [500, 64_000]]) {
      const nodes = Array.from({ length: count }, (_, i) => ({ id: String(i), type: 'image', data: { values: [] } }))
      // Nine document fields, plus revision. Each node has four values and an array.
      let left = limit - 10 - 5 * count
      for (const node of nodes) {
        const size = Math.min(1000, left)
        node.data.values = Array(size).fill(0)
        left -= size
      }
      assert.equal(left, 0)
      const doc = { id: '21', title: 'ok', revision: 1, nodes, edges: [] }
      await canvasApi.saveWorkflow(doc)
      nodes.at(-1).data.values.push(0)
      await assert.rejects(canvasApi.saveWorkflow(doc), { status: 422 })
    }
    assert.equal(posts, 3)
  })
}

if (!combined) test('view saves require the exact confirmed graph, editor and revision', async () => {
  const { createViewSaveGuard } = await import(source('model/save-merge'))
  const guard = createViewSaveGuard()
  const original = { ...graph, nodes: [{ id: '1', data: {} }, { id: '2', data: {} }] }
  const base = await fingerprintGraph(original, { revision: 3 })
  guard.accept('owner:42', base, original)
  assert.equal(guard.capture('owner:42', base, original), null)
  guard.accept('owner:42', base, original, true)
  const changed = { ...original, title: 'title', viewport: { ...graph.viewport, zoom: 0.4 } }
  assert.equal(guard.capture('other:42', base, original), null)
  assert.equal(guard.capture('owner:42', { ...base }, original), null)
  assert.equal(guard.capture('owner:42', base, { ...original, nodes: original.nodes.toReversed() }), null)
  assert.equal(guard.capture('owner:42', base, { ...original, nodes: [{ id: '1' }] }), null)
  assert.deepEqual(guard.capture('owner:42', base, changed), await fingerprintGraph(changed, { revision: 3 }))
  assert.equal(guard.capture('owner:42', base, changed), null, 'no receipt, retry with the full document')
  const payload = { ...changed, id: '42', revision: 3, save_view_only: true }
  globalThis.fetchCanvas = async (url, init) => {
    assert.equal(url, endpoint + '/42/view')
    assert.equal(init.method, 'PATCH')
    assert.deepEqual(JSON.parse(init.body), { title: 'title', revision: 3, viewport: changed.viewport, selected_node_id: null })
    return ok({ id: '42', revision: 4, save_view_supported: true })
  }
  assert.equal((await canvasApi.saveWorkflow(payload)).revision, 4)
  for (const ack of [{ id:'43', revision:4 }, { id:'42', revision:5 }, { id:'42', revision:4, save_view_supported:false }]) {
    globalThis.fetchCanvas = async () => ok({ save_view_supported: true, ...ack })
    await assert.rejects(canvasApi.saveWorkflow(payload), { status: 502 })
  }
  let attempts = 0
  globalThis.fetchCanvas = async () => { attempts++; return Response.json({ code: 409 }, { status: 409 }) }
  await assert.rejects(canvasApi.saveWorkflow(payload), { status: 409 })
  assert.equal(attempts, 1)
})
