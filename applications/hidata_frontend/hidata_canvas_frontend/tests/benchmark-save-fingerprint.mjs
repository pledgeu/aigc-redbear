// Node 24 isolated WebCrypto benchmark. CANVAS_SAVE_MERGE may point to a
// baseline copy of save-merge.ts. This does not measure HTTP or rendering.
import { pathToFileURL } from 'node:url'
const { fingerprintGraph } = await import(
  process.env.CANVAS_SAVE_MERGE
    ? pathToFileURL(process.env.CANVAS_SAVE_MERGE).href
    : '../src/features/canvas/model/save-merge.ts'
)
const native = crypto.subtle.digest.bind(crypto.subtle)
let inFlight = 0,
  peak = 0,
  calls = 0
crypto.subtle.digest = (...args) => {
  calls++
  peak = Math.max(peak, ++inFlight)
  return native(...args).finally(() => inFlight--)
}
for (const n of [100, 500, 1000, 5000, 10000]) {
  const graph = {
    title: 'bench',
    viewport: { zoom: 1, panX: 0, panY: 0 },
    nodes: Array.from({ length: n }, (_, i) => ({
      id: 'node' + i,
      type: 'text',
      x: i,
      y: i,
      inputs: { prompt: 'text' + i },
      data: { promptDraft: 'text' + i },
      config: { model: 'a' }
    })),
    edges: Array.from({ length: n - 1 }, (_, i) => ({
      id: 'edge' + i,
      source: 'node' + i,
      target: 'node' + (i + 1)
    }))
  }
  calls = 0
  peak = 0
  const start = performance.now()
  const fingerprint = fingerprintGraph(graph)
  const sync = performance.now() - start
  const output = await fingerprint
  const total = performance.now() - start
  console.log(
    n,
    peak,
    calls,
    sync.toFixed(1),
    total.toFixed(1),
    Buffer.from(await native('SHA-256', new TextEncoder().encode(JSON.stringify(output)))).toString('hex')
  )
}
