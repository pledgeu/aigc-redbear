// CANVAS_TEST_DIST=dist CHROME_EXECUTABLE=... PLAYWRIGHT_MODULE=... node tests/canvas-scale.browser.cjs
// Local production build with the same API fixtures as canvas-optimization. No provider calls.
const assert = require('node:assert/strict')
const fs = require('node:fs/promises')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const { fixture, graph } = require('./canvas-optimization.browser.cjs')

async function measure(browser, count) {
  const doc = graph(count, true)
  doc.nodes.forEach((node, index) => {
    node.x = 80 + (index % 100) * 640
    node.y = 100 + Math.floor(index / 100) * 520
    // Skip quoting. This run measures editor work without provider/network latency.
    node.data.promptDraft = node.inputs.prompt = ''
  })
  // Connect neighbors within each row, avoiding long return strokes at row wraps.
  doc.edges = doc.edges.filter((_, index) => (index + 1) % 100)
  const { context, page, errors, runs } = await fixture(browser, doc)
  try {
    // Hydration and its first fingerprints can outlive the very first paint.
    await page.waitForFunction(() => Array.from(document.querySelectorAll('.canvas-chat-button'))
      .some(b => b.textContent.trim() === '分享画布' && !b.disabled))
    const readyMs = await page.evaluate(() => performance.now())
    await page.waitForTimeout(550)
    const session = await context.newCDPSession(page)
    await session.send('HeapProfiler.collectGarbage')
    const { usedSize } = await session.send('Runtime.getHeapUsage')
    const api = process.env.CANVAS_TEST_LEGACY === '1' ? '/api/canvas/workflows' : '/api/canvas'
    const saveWithCopy = request => {
      if (request.method() !== 'POST' || new URL(request.url()).pathname !== api) return false
      return request.postDataJSON().nodes.length === count + 1
    }
    let saved, receivedAt
    page.on('request', request => {
      const observedAt = Date.now()
      if (!saved && saveWithCopy(request)) {
        saved = request
        receivedAt = observedAt
      }
    })
    const stats = await page.evaluate(async () => {
      const card = document.querySelector('[data-node-id="n0"]')
      const board = document.querySelector('.canvas-board')
      const stage = document.querySelector('.canvas-stage')
      const frame = () => new Promise(resolve => requestAnimationFrame(resolve))
      const sample = async dispatch => {
        const intervals = []
        let prev = await frame()
        for (let i = 0; i < 20; i++) {
          dispatch(i)
          const now = await frame()
          if (i >= 4) intervals.push(now - prev)
          prev = now
        }
        intervals.sort((a,b) => a - b)
        return { fps: 1000 * intervals.length / intervals.reduce((a,b) => a + b), p95: intervals[Math.ceil(intervals.length * .95) - 1] }
      }
      const started = performance.now()
      const rect = card.getBoundingClientRect()
      const pointer = (name, offset = 0) => (name === 'pointerdown' ? card : window).dispatchEvent(
        new PointerEvent(name, { bubbles: true, buttons: name === 'pointerup' ? 0 : 1,
          clientX: rect.x + 48 + offset, clientY: rect.y + 48, pointerId: 1, altKey: true })
      )
      pointer('pointerdown')
      pointer('pointerup')
      await frame()
      await frame()
      const selectMs = performance.now() - started
      if (!card.classList.contains('is-selected')) throw Error('selection failed')
      const initial = card.style.transform
      pointer('pointerdown')
      const drag = await sample(i => pointer('pointermove', (i + 1) * 4))
      if (card.style.transform === initial) throw Error('drag failed')
      const released = performance.now()
      pointer('pointerup', 80)
      await frame()
      await frame()
      const releaseMs = performance.now() - released
      const before = board.style.transform
      const zoom = await sample(i => stage.dispatchEvent(new WheelEvent('wheel', {
        bubbles: true, cancelable: true, ctrlKey: true, clientX: 420, clientY: 380, deltaY: i % 2 ? 5 : -6
      })))
      if (before === board.style.transform) throw Error('zoom failed')
      const createStart = performance.now()
      document.body.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, ctrlKey: true, key: 'd' }))
      await frame()
      await frame()
      const createMs = performance.now() - createStart
      const created = document.querySelector('.tap-node.is-selected')?.dataset.nodeId
      if (!created || created === 'n0') throw Error('duplicate failed')
      return { firstNodeMs: window.firstNodeAt, mounted: document.querySelectorAll('.tap-node').length,
        drag, zoom, selectMs, releaseMs, createMs, created, createStart: performance.timeOrigin + createStart }
    })
    // Duplication adds one node. The standalone API caps documents at 500.
    // Verify the actual recovery copy beyond the boundary, including graphs
    // too large for localStorage. The 499 case still exercises the last POST.
    const oversized = count >= 500 && process.env.CANVAS_TEST_LEGACY !== '1'
    let payload
    if (oversized) {
      const button = page.getByRole('button', { name: '导出草稿 JSON' })
      await button.waitFor({ timeout: 60000 })
      const [download] = await Promise.all([page.waitForEvent('download'), button.click()])
      payload = JSON.parse(await fs.readFile(await download.path(), 'utf8'))
      assert.equal(saved, undefined, 'do not send an unsaveable graph')
      assert.equal(payload.nodes.length, count + 1)
    } else {
      if (!saved) saved = await page.waitForRequest(saveWithCopy, { timeout: 60000 })
      payload = saved.postDataJSON()
    }
    assert.ok(payload.nodes.some(n => n.id === stats.created))
    assert.ok(payload.nodes.find(n => n.id === 'n0').x > 80, 'drag must be saved')
    assert.equal(payload.edges.length, doc.edges.length)
    // Browser and local fixture share a host clock. This includes Playwright's transport.
    const toSaveRequestMs = oversized ? null : receivedAt - stats.createStart
    if (!oversized) assert.ok(toSaveRequestMs >= 0)
    const maxLongTaskMs = await page.evaluate(async () => {
      const tasks = []
      const observer = new PerformanceObserver(list => tasks.push(...list.getEntries()))
      observer.observe({ type: 'longtask', buffered: true })
      await new Promise(resolve => setTimeout(resolve, 100))
      observer.disconnect()
      return Math.max(0, ...tasks.map(t => t.duration))
    })
    delete stats.created
    delete stats.createStart
    assert.deepEqual(errors, [])
    assert.deepEqual(runs, [])
    return { count, edges: doc.edges.length, heapMiB: usedSize / 1048576, readyMs, ...stats,
      toSaveRequestMs, saveBytes: saved?.postDataBuffer().length || 0, exported: oversized, maxLongTaskMs }
  } finally {
    await context.close()
  }
}

async function main() {
  assert.ok(process.env.CANVAS_TEST_DIST, 'Set CANVAS_TEST_DIST to a local Vite build')
  const browser = await chromium.launch({ executablePath: process.env.CHROME_EXECUTABLE })
  try {
    console.log(JSON.stringify({ chromium: browser.version() }))
    for (const count of [100, 499, 500, 1000, 5000, 10000]) {
      console.log(JSON.stringify(await measure(browser, count), (_, v) => typeof v === 'number' ? +v.toFixed(2) : v))
    }
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
