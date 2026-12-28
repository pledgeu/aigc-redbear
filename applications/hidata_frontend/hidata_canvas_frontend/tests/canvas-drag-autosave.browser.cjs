// Run against a local build with the same settings as canvas-scale.browser.cjs.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const { fixture, graph } = require('./canvas-optimization.browser.cjs')
const api = process.env.CANVAS_TEST_LEGACY === '1' ? '/api/canvas/workflows' : '/api/canvas'

async function check(browser) {
  const { context, page, runs, errors } = await fixture(browser, graph())
  try {
    const save = (prompt) => page.waitForResponse(response => {
      const request = response.request()
      if (request.method() !== 'POST' || new URL(request.url()).pathname !== api) return false
      const node = request.postDataJSON().nodes.find(item => item.id === 'n0')
      return response.ok() && node.x > 80 && node.inputs.prompt === prompt
    })
    const [exits] = await Promise.all([
      page.evaluate(async () => {
        const card = document.querySelector('[data-node-id="n0"]')
        const frame = () => new Promise(resolve => requestAnimationFrame(resolve))
        const results = []
        for (const event of ['pointerup', 'pointercancel', 'blur', 'pointermove']) {
          const rect = card.getBoundingClientRect()
          const pointer = (name, dx, buttons) => new PointerEvent(name, {
            bubbles: true, buttons, clientX: rect.x + 40 + dx, clientY: rect.y + 40, pointerId: 4
          })
          const initial = card.style.transform
          card.dispatchEvent(pointer('pointerdown', 0, 1))
          window.dispatchEvent(pointer('pointermove', 45, 1))
          await frame()
          if (event === 'pointermove') {
            const editor = card.querySelector('#tapflow-prompt')
            editor.textContent = 'during drag'
            editor.dispatchEvent(new InputEvent('input', { bubbles: true }))
            await frame()
          }
          window.dispatchEvent(event === 'blur' ? new Event(event) : pointer(event, 45, 0))
          await frame()
          const dropped = card.style.transform
          window.dispatchEvent(pointer('pointermove', 100, 0))
          await frame()
          if (initial === dropped || dropped !== card.style.transform || card.classList.contains('is-dragging')) {
            throw Error('drag did not move or release on ' + event)
          }
          results.push(event)
        }
        return results
      }),
      save('during drag')
    ])
    // A subsequent prompt-only edit relies on the document watcher, without another drag.
    await Promise.all([save('after release'), page.locator('#tapflow-prompt').fill('after release')])
    assert.deepEqual(errors, [])
    assert.deepEqual(runs, [])
    console.log(JSON.stringify({ api, exits, saves: ['during drag', 'after release'] }))
  } finally {
    await context.close()
  }
}

async function main() {
  assert.ok(process.env.CANVAS_TEST_DIST, 'Set CANVAS_TEST_DIST to a local Vite build')
  const browser = await chromium.launch({ executablePath: process.env.CHROME_EXECUTABLE })
  try {
    await check(browser)
  } finally {
    await browser.close()
  }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
