// Real production bundles with every network request intercepted by the fixture.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright")
const { fixture, graph } = require("./canvas-optimization.browser.cjs")
const legacy = process.env.CANVAS_TEST_LEGACY === "1"
const api = legacy ? "/api/canvas/workflows" : "/api/canvas"
const version = legacy ? "combined" : "dev"
const wait = Number(process.env.QUEUE_OBSERVE_MS || 9000)

async function scenario(browser, test, doc) {
  if (!legacy) {
    delete doc.save_epoch
    delete doc.save_tokens
  }
  const scope = await fixture(browser, doc, undefined, { policy: true })
  try {
    await test(scope)
    assert.deepEqual(scope.errors, [])
  } finally {
    await scope.context.close()
  }
}

async function changeTitle(page, text) {
  await page.locator(".canvas-title-label").click({ timeout: 5000 })
  const input = page.locator(".canvas-title-input")
  await input.fill(text)
  await input.press("Enter")
}

async function testQueue(browser) {
  const doc = graph(50)
  Object.assign(doc.nodes[1], { taskId: "GT-QUEUE", status: "running" })
  await scenario(browser, async ({ page }) => {
    let polls = 0, saves = 0
    page.on("request", req => {
      if (req.method() === "POST" && new URL(req.url()).pathname === api) saves++
    })
    await page.route("**/GT-QUEUE", route => route.fulfill({ json: { code: 200, data: {
      task_id: "GT-QUEUE", status: "running", generation_stage: "queued",
      progress: ++polls % 90, queue_wait_seconds: polls, retry_after_ms: 1000,
    } } }))
    await page.waitForTimeout(wait)
    assert.ok(polls >= 3, "must actually poll")
    assert.equal(saves, 0, "progress changes alone must not create revisions")
    await changeTitle(page, "real edit")
    await page.waitForTimeout(2200)
    assert.equal(saves, 1, "real edits must still be saved")
    console.log(version, wait, "ms queued, polls", polls, "clock writes 0, user writes", saves)
  }, doc)
}

async function testRejection(browser, code) {
  await scenario(browser, async ({ page }) => {
    let saves = 0
    await page.route("**" + api, async route => {
      if (route.request().method() !== "POST") return route.fallback()
      const raw = route.request().postData()
      assert.equal(JSON.parse(raw).nodes.length, 500)
      saves++
      if (process.env.CANVAS_TEST_PAYLOADS && code === 422 && saves === 1) {
        fs.writeFileSync(path.join(process.env.CANVAS_TEST_PAYLOADS, version + "-500.json"), raw)
      }
      if (code === 413) return route.fulfill({ status: 413, contentType: "text/html", body: "too large" })
      return route.fulfill({ status: code, json: { code, message: "画布内容无效或超过保存限制" } })
    })
    await changeTitle(page, "Edited")
    const download = page.getByRole("button", { name: "导出草稿 JSON" })
    await download.waitFor({ timeout: 5000 })
    await page.waitForTimeout(6100)
    assert.equal(saves, 1)
    assert.match(await page.locator("body").innerText(), /云端未保存/)
    const [file] = await Promise.all([page.waitForEvent("download", { timeout: 4000 }), download.click()])
    const json = JSON.parse(fs.readFileSync(await file.path(), "utf8"))
    assert.equal(json.title, "Edited")
    assert.equal(json.nodes.length, 500)
    await changeTitle(page, "Revised")
    await page.waitForTimeout(2100)
    assert.equal(saves, 2, "editing rejected content must allow a new attempt")
    console.log(version, "500 nodes", code, "one attempt, draft export and edit retry pass")
  }, graph(500, true))
}

async function testLostReceipt(browser, loss) {
  await scenario(browser, async ({ page }) => {
    const posts = [], lookups = [], saved = []
    let polls = 0
    page.on("request", req => {
      if (req.method() === "POST" && new URL(req.url()).pathname === api) saved.push(req.postDataJSON().nodes[0])
    })
    await page.route("**/run-node", route => {
      posts.push(route.request().headers()["idempotency-key"])
      if (loss) return route.abort("failed")
      return route.fulfill({ status: 503, json: { code: 503, message: "busy" } })
    })
    await page.route(/\/(?:run-node-)?submissions\//, route => {
      lookups.push(decodeURIComponent(new URL(route.request().url()).pathname.split("/").pop()))
      return route.fulfill({ json: { code: 200, success: true, data: {
        task_id: "GT-LOST", status: "running", workflow_id: "21", canvas_id: "21", node_id: "n0",
      } } })
    })
    await page.route("**/GT-LOST", route => {
      if (++polls === 1) return route.fulfill({ status: 409, json: { code: 409, message: "状态更新冲突" } })
      return route.fulfill({ json: { code: 200, data: {
        task_id: "GT-LOST", status: "running", generation_stage: "provider",
      } } })
    })
    await page.locator('[data-node-id="n0"]').click()
    await page.getByRole("button", { name: "开始生成", exact: true }).click({ timeout: 5000 })
    await page.waitForTimeout(7500)
    assert.equal(posts.length, 1)
    assert.ok(posts[0] && lookups.length && lookups.every(k => k === posts[0]))
    assert.ok(polls >= 2)
    assert.ok(saved.some(n => n.taskId === "GT-LOST"))
    assert.ok(!saved.some(n => n.status === "failed"))
    console.log(version, loss ? "lost" : "503", "one dispatch, recovered original key, GET 409 retried")
  }, graph(1))
}

async function main() {
  assert.ok(process.env.CANVAS_TEST_DIST, "provide a local production build")
  const browser = await chromium.launch({ executablePath: process.env.CHROME_EXECUTABLE, headless: true })
  try {
    await Promise.all([
      testQueue(browser), testLostReceipt(browser, true), testLostReceipt(browser, false),
      testRejection(browser, 422), testRejection(browser, 413),
    ])
  } finally {
    await browser.close()
  }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
