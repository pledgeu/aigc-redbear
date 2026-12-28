// Real editor and local API fixture. No account, upload or paid task is used.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const { fixture, graph } = require('./canvas-optimization.browser.cjs')

async function writeTitle(page, title) {
  await page.locator('.canvas-title-label').click()
  const input = page.locator('.canvas-title-input')
  await input.fill(title)
  await input.press('Enter')
}

async function run(browser, overlapping, completion = false) {
  const initial = graph(2)
  if (completion) Object.assign(initial.nodes[1], { status: 'running', taskId: 'audit-job' })
  delete initial.save_epoch
  delete initial.save_tokens
  const { page, context, errors } = await fixture(browser, initial, undefined, { policy: true })
  try {
    const latest = structuredClone(initial)
    if (completion) {
      await page.route('**/api/canvas/tasks/audit-job', async route => {
        latest.revision = 2
        const url = '/api/upload/content/12'
        const outputs = { task_id: 'audit-job', image_url: url, public_url: url }
        Object.assign(latest.nodes[1], { status: 'succeeded', outputUrl: url, outputs })
        return route.fulfill({ json: { code: 200, data: {
          task_id: 'audit-job', status: 'succeeded', output_url: url, outputs, canvas_id: '21', revision: 2
        } } })
      })
    } else latest.revision++
    if (overlapping) latest.title = 'other tab'
    latest.nodes[1].x = 3460
    const writes = []
    await page.route('**/api/canvas/21', route => route.fulfill({ json: { code: 200, data: latest } }))
    await page.route('**/api/canvas', async route => {
      const request = route.request().postDataJSON()
      writes.push(request)
      if (request.revision !== latest.revision) return route.fulfill({ status: 409, json: { code: 409, success: false } })
      Object.assign(latest, request, { revision: latest.revision + 1 })
      return route.fulfill({ json: { code: 200, data: latest } })
    })
    if (completion) {
      for (let i = 0; i < 80 && latest.revision === 1; i++) await page.waitForTimeout(100)
      assert.equal(latest.revision, 2)
    }
    await writeTitle(page, 'current tab')
    const confirm = page.getByRole('button', { name: '合并本页修改' })
    if (overlapping) {
      await confirm.waitFor({ timeout: 8000 })
      await page.waitForTimeout(2500)
      assert.equal(writes.length, 1, 'a blocked conflict must not be retried')
      assert.equal(latest.title, 'other tab')
      assert.ok(await page.evaluate(() => Object.keys(localStorage).some(k =>
        k.includes('.pending.') && JSON.parse(localStorage[k]).title === 'current tab')))
      await page.reload()
      await confirm.waitFor({ timeout: 8000 })
      assert.equal(writes.length, 1, 'refresh must not silently accept the overlap')
      await confirm.click()
    }
    for (let i = 0; i < 90 && writes.length < 2; i++) await page.waitForTimeout(100)
    assert.deepEqual(writes.map(write => write.revision), [1, 2])
    assert.equal(latest.nodes[1].x, 3460)
    assert.equal(latest.title, 'current tab')
    if (completion) {
      assert.equal(latest.nodes[1].status, 'succeeded')
      assert.equal(latest.nodes[1].taskId, 'audit-job')
      assert.equal(latest.nodes[1].outputUrl, '/api/upload/content/12')
    }
    assert.equal(await confirm.count(), 0)
    assert.deepEqual(errors, [])
    console.log('PASS', completion ? 'terminal task result survives a newer edit' : overlapping ? 'explicit conflict confirmation after refresh' : 'independent edits rebase automatically')
  } finally {
    await context.close()
  }
}

async function createConflict(browser) {
  const { page, context, errors } = await fixture(browser, graph(), undefined, { policy: true })
  try {
    await page.goto(new URL('/canvas?new=1', page.url()).href)
    await page.getByRole('button', { name: '文字创作' }).click({ timeout: 8000 })
    const creates = []
    await page.route('**/api/canvas', async route => {
      const request = route.request().postDataJSON()
      creates.push(request)
      if (creates.length === 1) return route.fulfill({ status: 409, json: { code: 409, success: false } })
      return route.fulfill({ json: { code: 200, data: { ...request, id: 23, revision: 1 } } })
    })
    await page.getByRole('button', { name: '新建文本' }).click()
    const confirm = page.getByRole('button', { name: '另存新画布' })
    await confirm.waitFor({ timeout: 8000 })
    assert.equal(creates.length, 1)
    await confirm.click()
    await page.waitForFunction(() => Object.keys(localStorage).some(k =>
      k.endsWith('.workflow.23') && JSON.parse(localStorage[k]).cloudSynced === true), null, { timeout: 8000 })
    assert.equal(creates.length, 2)
    assert.ok(creates[0].client_id && creates[1].client_id)
    assert.notEqual(creates[0].client_id, creates[1].client_id)
    assert.deepEqual(creates[0].nodes, creates[1].nodes)
    assert.deepEqual(errors, [])
    console.log('PASS conflicting client ID requires explicit save as a new canvas')
  } finally {
    await context.close()
  }
}

;(async () => {
  const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_EXECUTABLE })
  try {
    await createConflict(browser)
    await run(browser, false, true)
    await run(browser, false)
    await run(browser, true)
  } finally {
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
