import assert from 'node:assert/strict'
import test from 'node:test'
import { fetchPublicModels, searchModels } from '../src/pages/models/public-models.ts'

const entries = [
  { code: 'video-v2-5', name: 'Video 2.5', model_type: 'video' },
  { code: 'image-v3', name: '图像模型', model_type: 'image' },
]

test('visitors load the public catalog without account credentials or pricing requests', async t => {
  const request = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/ai/public-models')
    assert.equal(options.credentials, 'omit')
    assert.equal(options.method ?? 'GET', 'GET')
    return Response.json({ items: entries })
  })
  assert.deepEqual(await fetchPublicModels(), entries)
  assert.equal(request.mock.callCount(), 1)
})

test('a failed response cannot be confused with an empty catalog', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({}, { status: 503 }))
  await assert.rejects(fetchPublicModels(), /无法加载/)
  request.mock.mockImplementation(async () => Response.json({ items: [{ code: 'incomplete' }] }))
  await assert.rejects(fetchPublicModels(), /不完整/)
  request.mock.mockImplementation(async () => Response.json({ items: [] }))
  assert.deepEqual(await fetchPublicModels(), [])
})

test('search handles model names, codes, case and common version separators', () => {
  assert.deepEqual(searchModels(entries, ' ViDeO 2-5 '), [entries[0]])
  assert.deepEqual(searchModels(entries, 'IMAGE V3'), [entries[1]])
  assert.deepEqual(searchModels(entries, '图像'), [entries[1]])
  assert.deepEqual(searchModels(entries, ''), entries)
  assert.deepEqual(searchModels(entries, 'unknown'), [])
})

test('search accepts visible CRB labels and preserves codes for joining the price table', () => {
  const wan = { code: 'redbearhub-happywan', name: 'HappyWan', model_type: 'video' }
  for (const query of ['aicrb', 'www.aicrb.com · happywan', 'redbearhub-happywan']) {
    assert.deepEqual(searchModels([...entries, wan], query), [wan])
    assert.equal(wan.code, 'redbearhub-happywan')
  }
})
