import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'
import { reactive } from 'vue'
import type { CanvasHistorySnapshot } from '../src/features/canvas/model/canvas-history.ts'

const combined = process.env.CANVAS_COMBINED_FRONTEND
const source = process.env.CANVAS_HISTORY_SOURCE
const historyModule = source ? pathToFileURL(source) : combined
  ? pathToFileURL(combined + '/src/features/canvas/model/canvasHistory.ts')
  : new URL('../src/features/canvas/model/canvas-history.ts', import.meta.url)
const { createCanvasHistory } = await import(historyModule.href)

function graph(count = 1): CanvasHistorySnapshot {
  return {
    title: 'test', panX: 0, panY: 20, zoom: .7,
    nodes: Array.from({ length: count }, (_, i) => ({
      id: 'n' + i, name: 'image ' + i, type: 'image', x: i * 490, y: 120,
      inputs: { prompt: 'test image' }, outputs: {}, data: { promptDraft: 'test image' },
      inputPorts: [], outputPorts: [], config: { model: 'Image2.5', ratio: '1:1', resolution: '2k' }, status: 'idle'
    })),
    edges: Array.from({ length: count - 1 }, (_, i) => ({
      id: 'e' + i, source: 'n' + i, target: 'n' + (i + 1), sourceOutput: 'image_url', targetInput: 'reference_images'
    }))
  }
}

function editor(limit = 50) {
  const live = graph(2)
  let availability = { undo: false, redo: false }
  const history = createCanvasHistory({
    historyLimit: limit, readSnapshot: () => live, canCommit: () => true, notify() {},
    applySnapshot: (restored: CanvasHistorySnapshot) => Object.assign(live, restored, { zoom: Math.min(restored.zoom, 1) }),
    settleApply: (release: () => void) => release(),
    onAvailabilityChange: (state: typeof availability) => { availability = state }
  })
  history.resetBaseline()
  return { live, history, available: () => availability }
}

test('undo captures outstanding edits and redo restores nested content, edges and viewport', () => {
  const { live, history, available } = editor()
  const oldNode = live.nodes[0]!
  oldNode.inputs.prompt = 'second'
  live.panX = 12
  history.commit()
  oldNode.inputs.prompt = 'third'
  live.edges.pop()
  live.panX = 50
  assert.equal(history.undo(), true)
  oldNode.inputs.prompt = 'stale reference'
  assert.equal(live.nodes[0]!.inputs.prompt, 'second')
  assert.equal(live.edges.length, 1)
  assert.equal(live.panX, 12)
  assert.deepEqual(available(), { undo: true, redo: true })
  assert.equal(history.redo(), true)
  assert.equal(live.nodes[0]!.inputs.prompt, 'third')
  assert.equal(live.edges.length, 0)
  assert.equal(live.panX, 50)
  assert.equal(history.redo(), false)
})

test('history limits evict the oldest snapshot, ignore duplicate commits and clear redo on a new branch', () => {
  const { live, history, available } = editor(2)
  for (const title of ['B', 'C', 'D']) {
    live.title = title
    history.commit()
    history.commit()
  }
  assert.equal(history.undo(), true)
  assert.equal(live.title, 'C')
  assert.equal(history.undo(), true)
  assert.equal(live.title, 'B')
  assert.equal(history.undo(), false)
  assert.deepEqual(available(), { undo: false, redo: true })
  live.title = 'new edit'
  assert.equal(history.redo(), false)
  assert.deepEqual(available(), { undo: true, redo: false })
  history.resetBaseline()
  assert.deepEqual(available(), { undo: false, redo: false })
})

test('a viewport normalized by the editor after undo does not invalidate redo', () => {
  const { live, history } = editor()
  live.zoom = 2
  history.commit()
  live.zoom = .5
  history.commit()
  assert.equal(history.undo(), true)
  assert.equal(live.zoom, 1)
  assert.equal(history.redo(), true)
  assert.equal(live.zoom, .5)
})

if (process.env.CANVAS_HISTORY_BENCH === '1') test('history commit timing on a reactive graph', t => {
  for (const count of [100, 500, 1000, 5000, 10000]) {
    const live = reactive(graph(count))
    const history = createCanvasHistory({ readSnapshot: () => live, canCommit: () => true, applySnapshot() {}, notify() {} })
    history.resetBaseline()
    const samples: number[] = []
    for (let i = 0; i < 9; i++) {
      live.nodes[0]!.x++
      const start = performance.now()
      history.commit()
      if (i >= 2) samples.push(performance.now() - start)
    }
    samples.sort((a, b) => a - b)
    t.diagnostic(JSON.stringify({ count, medianCommitMs: +samples[3]!.toFixed(2) }))
  }
})
