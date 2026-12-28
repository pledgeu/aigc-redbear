import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
import { registerSourceHooks } from './support/sourceHooks.ts'

const stub = source => 'data:text/javascript,' + encodeURIComponent(source)
const auth = stub('export const authFetch = (...args) => globalThis.uploadFetch(...args), getCachedUser = () => ({ id: 1 })')
const review = stub('export const reviewUserId = () => 0')
const hooks = registerSourceHooks({
  '/shared/api/auth': auth, '/services/auth': auth,
  '/shared/api/project-review': review, '/services/projectReview': review
})
const load = (dev, legacy) => import(process.env.CANVAS_RECOVERY_SOURCE
  ? pathToFileURL(process.env.CANVAS_RECOVERY_SOURCE + '/canvas/' + legacy + '.ts').href
  : '../src/features/canvas/' + dev + '.ts')
const { canvasApi } = await load('api/canvas-api', 'api/canvasApi')
const { createCanvasUploadOutbox } = await load('model/upload-outbox', 'model/uploadOutbox')
const { publicGenerationError, publicActionMessage, referenceUploadNotice, referenceUploadRetryNotice } =
  await load('model/action-notice', 'model/actionNotice')
globalThis.window = { setTimeout, clearTimeout }
test.after(() => {
  hooks.deregister()
  delete globalThis.window
  delete globalThis.uploadFetch
})

const success = () => Response.json({ data: { file_id: 3, url: '/api/upload/content/3' } })
const createRecord = id => ({ id, nodeId: 'image', userId: 1, file: new File(['file'], 'image.png') })
const setup = (respond, backup = true) => {
  const files = new Map()
  const requests = [], errors = [], timers = new Map()
  globalThis.uploadFetch = async (path, init) => {
    assert.equal(path, '/api/upload/reference')
    requests.push(init.body.get('upload_recovery_id'))
    return respond(requests.length)
  }
  const makeQueue = () => createCanvasUploadOutbox({
    userId: 1, online: () => true, isCurrent: () => true,
    store: {
      put: async record => {
        if (!backup) throw new Error('disk full')
        files.set(record.id, { ...record })
      },
      get: async id => files.get(id),
      remove: async id => files.delete(id)
    },
    upload: record => canvasApi.uploadMedia(record.file, { uploadRecoveryId: record.id }),
    failed: record => errors.push(referenceUploadNotice(record.rejectedStatus) || referenceUploadRetryNotice),
    backupFailed: () => {},
    setTimer: (callback, ms) => { timers.set(ms, callback); return ms },
    clearTimer: id => timers.delete(id)
  })
  return { makeQueue, files, requests, errors, timers }
}

for (const [status, response] of [
  [409, () => Response.json({ code: 409, message: 'upload conflict' }, { status: 409 })],
  [415, () => Response.json({ detail: '文件真实类型与声明的.png格式不匹配' }, { status: 415 })],
  [413, () => new Response('<html>Content Too Large</html>', { status: 413 })],
  [415, () => Response.json({ code: 415, message: 'private provider diagnostic' })]
]) {
  test('rejected upload ' + status + ' keeps local backup and blocks retry after focus or reload (' + response().status + ')', async () => {
    const { makeQueue, files, requests, errors, timers } = setup(n => n === 1 ? response() : success())
    const first = makeQueue()
    await assert.rejects(first.add(createRecord('original')), { status })
    assert.equal(timers.size, 0)
    first.retry()
    first.dispose()
    const queue = makeQueue()
    const restored = await queue.restore('original')
    assert.equal(await restored.file.text(), 'file')
    assert.equal(restored.rejectedStatus, status)
    await assert.rejects(queue.add(restored, true), { status })
    queue.retry()
    assert.deepEqual(requests, ['original'])
    assert.equal(timers.size, 0)
    const message = errors[0]
    assert.match(message, { 409: /重新选择/, 413: /压缩/, 415: /重新导出/ }[status])
    assert.equal(publicGenerationError(message), message)
    assert.equal(publicActionMessage('素材错误: ' + message), message)
    assert.equal(publicGenerationError(message + ' private'), '当前算力紧张，请稍后重试。')
    await queue.add(createRecord('replacement'))
    assert.deepEqual(requests, ['original', 'replacement'])
    assert.ok(files.has('original'))
    assert.ok(!files.has('replacement'))
    queue.dispose()
  })
}

test('upload retry remains available for network failures and temporary server errors', async () => {
  const { makeQueue, requests, timers, errors } = setup(n => {
    if (n === 1) throw new TypeError('offline')
    if (n === 2) return Response.json({ message: 'busy' }, { status: 503 })
    return success()
  })
  const queue = makeQueue()
  await assert.rejects(queue.add(createRecord('pending')), /offline/)
  assert.equal(publicGenerationError(errors[0]), referenceUploadRetryNotice)
  timers.get(2000)()
  await new Promise(resolve => setImmediate(resolve))
  assert.ok(timers.has(4000))
  queue.retry()
  await new Promise(resolve => setImmediate(resolve))
  assert.deepEqual(requests, ['pending', 'pending', 'pending'])
  assert.ok(!queue.has('pending'))
  queue.dispose()
})

test('a rejected upload without a durable backup still protects the in-memory file', async () => {
  const { makeQueue, requests } = setup(() => Response.json({}, { status: 415 }), false)
  const queue = makeQueue()
  await assert.rejects(queue.add(createRecord('unprotected')), { status: 415 })
  assert.ok(queue.hasUnprotectedFiles())
  queue.retry()
  assert.deepEqual(requests, ['unprotected'])
  queue.dispose()
})
