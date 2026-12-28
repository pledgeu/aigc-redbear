import assert from 'node:assert/strict'
import test from 'node:test'
import { createServer } from 'vite'

test('local preview opens the sample graph and saves edits without a backend', async t => {
  const server = await createServer({
    server: { middlewareMode: true, hmr: false },
    optimizeDeps: { noDiscovery: true, include: [] },
    appType: 'custom',
    define: { 'import.meta.env': JSON.stringify({ MODE: 'development', VITE_MOCK_ENABLED: 'true' }) }
  })
  t.after(() => server.close())
  const storage = new Map()
  globalThis.window = { addEventListener() {}, location: { search: '' }, setTimeout, clearTimeout }
  globalThis.localStorage = {
    getItem: key => storage.get(key) ?? null,
    setItem: (key, value) => storage.set(key, value),
    removeItem: key => storage.delete(key)
  }
  t.after(() => {
    delete globalThis.window
    delete globalThis.localStorage
  })
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({ code: 501 }, { status: 501 }))
  const { canvasApi } = await server.ssrLoadModule('/src/features/canvas/api/canvas-api.ts')
  const sample = await canvasApi.getWorkflow('preview-demo')
  assert.equal(sample.nodes.length, 3)
  assert.equal(sample.edges.length, 2)
  assert.equal((await canvasApi.listWorkflows(1))[0].id, sample.id)
  const saved = await canvasApi.saveWorkflow({ ...sample, title: '演示草稿' })
  assert.equal(saved.id, sample.id)
  server.moduleGraph.invalidateAll()
  const reloaded = await server.ssrLoadModule('/src/features/canvas/api/canvas-api.ts')
  assert.equal((await reloaded.canvasApi.getWorkflow(sample.id)).title, '演示草稿')
  assert.equal(fetch.mock.callCount(), 0)
})
