// Run with CANVAS_TEST_DIST pointing to a local production build. The fixture
// serves all requests offline. FFmpeg supplies actual MPEG-4 Part 2 and H.264.
const assert = require('node:assert/strict')
const { execFileSync } = require('node:child_process')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const { fixture, graph } = require('./canvas-optimization.browser.cjs')

function clip(codec, audio = false) {
  return execFileSync('ffmpeg', [
    '-loglevel', 'error', '-nostdin', '-f', 'lavfi', '-i', 'color=c=red:size=128x128:rate=24',
    ...(audio ? ['-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=44100', '-c:a', 'aac'] : []),
    '-t', '1', '-c:v', codec, '-threads', '1', '-pix_fmt', 'yuv420p',
    '-movflags', 'frag_keyframe+empty_moov', '-f', 'mp4', 'pipe:1'
  ], { timeout: 15000 })
}

async function check(browser, source, preview, delayed, withAudio = false) {
  const doc = graph(1, false, 'video')
  if (process.env.CANVAS_TEST_LEGACY !== '1') {
    delete doc.save_epoch
    delete doc.save_tokens
  }
  const url = '/api/upload/content/123'
  Object.assign(doc.nodes[0], {
    status: 'succeeded', outputUrl: url, outputs: { video_url: url, file_id: 123 },
    data: { src: url, fileName: 'clip.mp4', fileId: 123, mime: 'video/mp4' }
  })
  Object.assign(doc.nodes[0].config, {
    model: 'vidu-q3-pro-t2v', resolution: '720p', ratio: '16:9', generation_mode: 'text_to_video'
  })
  const { page, context, errors, runs } = await fixture(browser, doc, undefined, { policy: true })
  const calls = []
  try {
    let start
    await page.route('**' + url + '*', route => {
      if (new URL(route.request().url()).searchParams.has('thumbnail')) return route.abort()
      start ??= Date.now()
      const elapsed = Date.now() - start
      const ready = !delayed || elapsed >= 1300
      calls.push({ elapsed, ready })
      return route.fulfill({
        status: 200, contentType: 'video/mp4', body: ready ? preview : source,
        headers: { 'Cache-Control': 'private, no-store' }
      })
    })
    await page.reload()
    await page.locator('[data-node-id="n0"]').click()
    const selector = '[data-node-id="n0"] video[data-local-asset]'
    await page.waitForFunction(selector => {
      const video = document.querySelector(selector)
      return video?.readyState >= 2 && video.videoWidth === 128 && !video.error
    }, selector, { timeout: 8000 })
    assert.equal(calls[0].ready, !delayed)
    assert.ok(calls.at(-1).ready)
    assert.ok(calls.length <= (delayed ? 4 : 1), JSON.stringify(calls))
    const count = calls.length
    await page.waitForTimeout(1200)
    assert.equal(calls.length, count)
    assert.equal(runs.length, 0)
    assert.deepEqual(errors, [])
    console.log(delayed ? (withAudio ? 'Delayed preview with AAC' : 'Delayed preview') : 'Portable source', calls)
  } finally {
    await context.close()
  }
}

;(async () => {
  assert.ok(process.env.CANVAS_TEST_DIST, 'Use a local build')
  const source = clip('mpeg4')
  const preview = clip('libx264')
  const audioSource = clip('mpeg4', true)
  const audioPreview = clip('libx264', true)
  const browser = await chromium.launch({ executablePath: process.env.CHROME_EXECUTABLE, headless: true })
  try {
    await Promise.all([
      check(browser, source, preview, false),
      check(browser, source, preview, true),
      check(browser, audioSource, audioPreview, true, true)
    ])
  } finally {
    await browser.close()
  }
})().catch(error => { console.error(error); process.exitCode = 1 })
