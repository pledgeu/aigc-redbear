import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'

const combined = process.env.CANVAS_RECOVERY_SOURCE
const { createVideoPreviewRecovery } = await import(combined
  ? pathToFileURL(combined + '/canvas/model/videoPreviewRecovery.ts').href
  : '../src/features/canvas/model/video-preview-recovery.ts')

class Video {
  src = 'https://canvas.invalid/api/upload/content/32?session_retry=1'
  isConnected = true
  played = { length: 0 }
  readyState = 0
  error = { code: 4 }
  loads = 0
  load() { this.loads++ }
}

function setup(t) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 10000 })
  globalThis.HTMLVideoElement = Video
  globalThis.document = Object.assign(new EventTarget(), { hidden: false })
  globalThis.window = { location: new URL('https://canvas.invalid/'), setTimeout, clearTimeout }
  const queue = createVideoPreviewRecovery()
  const retry = video => queue.retry({ currentTarget: video })
  t.after(() => {
    queue.dispose()
    delete globalThis.window
    delete globalThis.document
    delete globalThis.HTMLVideoElement
  })
  return { retry, dispose: queue.dispose, advance: ms => t.mock.timers.tick(ms) }
}

test('decode retry reopens the unchanged URL with bounded delays and deduplicates error events', t => {
  const { retry, advance } = setup(t)
  const video = new Video()
  const original = video.src
  for (const delay of [1000, 2500, 6000, 12000, 25000, 45000]) {
    const before = video.loads
    assert.equal(retry(video), true)
    assert.equal(retry(video), true)
    advance(delay - 1)
    assert.equal(video.loads, before)
    advance(1)
    assert.equal(video.loads, before + 1)
    assert.equal(video.src, original)
  }
  assert.equal(retry(video), false)
  video.src = 'https://canvas.invalid/api/upload/content/33'
  assert.equal(retry(video), true)
  video.error = null
  advance(2000)
  assert.equal(video.loads, 6)
})

test('a readable audio stream without video dimensions only retries while paused and blank', t => {
  const { retry, advance } = setup(t)
  const video = Object.assign(new Video(), {
    paused: true, error: null, readyState: 4, videoWidth: 0, videoHeight: 0
  })
  assert.ok(retry(video))
  advance(1000)
  assert.equal(video.loads, 1)
  assert.ok(retry(video))
  video.videoWidth = video.videoHeight = 128
  advance(2500)
  assert.equal(video.loads, 1)
  assert.equal(retry(video), false)
  video.videoWidth = video.videoHeight = 0
  video.paused = false
  assert.equal(retry(video), false)
})

test('already playing, metadata-ready, unmanaged or disconnected videos are unaffected', t => {
  const { retry, advance, dispose } = setup(t)
  for (const patch of [
    { src: 'https://other.invalid/api/upload/content/32' }, { src: 'blob:https://canvas.invalid/id' },
    { src: 'https://canvas.invalid/api/upload/content/32?thumbnail=true' },
    { src: 'https://canvas.invalid/api/upload/media-content?url=/api/upload/content/32' },
    { played: { length: 1 } }, { readyState: 4 }, { error: { code: 2 } }, { error: null },
    { isConnected: false }
  ]) {
    assert.equal(retry(Object.assign(new Video(), patch)), false)
  }
  assert.equal(retry({}), false)
  for (const patch of [{ isConnected: false }, { src: 'https://canvas.invalid/api/upload/content/34' }]) {
    const video = new Video()
    video.error.code = 3
    assert.equal(retry(video), true)
    Object.assign(video, patch)
    advance(1500)
    assert.equal(video.loads, 0)
  }
  const video = new Video()
  assert.ok(retry(video))
  dispose()
  advance(10000)
  assert.equal(video.loads, 0)
  assert.equal(retry(video), false)
})

test('background tabs pause retries and foreground loads are spaced across the page', t => {
  const { retry, advance } = setup(t)
  const videos = [new Video(), new Video(), new Video()]
  for (const video of videos) assert.ok(retry(video))
  document.hidden = true
  advance(20000)
  assert.deepEqual(videos.map(v => v.loads), [0, 0, 0])
  document.hidden = false
  document.dispatchEvent(new Event('visibilitychange'))
  advance(0)
  assert.deepEqual(videos.map(v => v.loads), [1, 0, 0])
  advance(249)
  assert.deepEqual(videos.map(v => v.loads), [1, 0, 0])
  advance(1)
  assert.deepEqual(videos.map(v => v.loads), [1, 1, 0])
  advance(250)
  assert.deepEqual(videos.map(v => v.loads), [1, 1, 1])
})
