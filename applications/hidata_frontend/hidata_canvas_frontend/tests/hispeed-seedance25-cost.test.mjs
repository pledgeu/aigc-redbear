import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'

const combined = process.env.CANVAS_COMBINED_FRONTEND
const root = combined ? pathToFileURL(combined + '/src/features/') : new URL('../src/features/', import.meta.url)
const { videoReferenceSeconds } = await import(new URL('canvas/model/happywan-cost.ts', root).href)
const { getGenerationCreditCost } = await import(new URL('generation-task/model/pricing.ts', root).href)
const code = 'hispeed-seedance-2-5'
const pricingConfig = {
  currency: 'CNY', sale_rule: { mode: 'multiplier', multiplier: '1' },
  quote_rule: {
    strategy: 'video_duration', bill_input_duration: true, minimum_input_duration_matches_output: true,
    price_per_second: { '720p': '1.729728', '720p_with_video_input': '1.0378368' }
  }
}
const a = { nodeId: 'a', url: '/api/upload/content/11' }
const b = { nodeId: 'b', url: '/api/upload/content/12' }
const sources = [{ id: 'a', url: a.url, duration: 3 }, { id: 'b', url: b.url, duration: 7 }]

test('HiSpeed uses the video input tariff and the longer of output or unique input duration', () => {
  const estimate = (references, media = sources) => getGenerationCreditCost('video', code, '720p', 5, 0, {
    pricingConfig, inputRoles: references.map(() => 'reference_video'),
    inputVideoDuration: videoReferenceSeconds(code, true, references, media)
  })
  assert.equal(estimate([]), 865)
  assert.equal(estimate([a]), 1038)
  assert.equal(estimate([a, b, a]), 1557)
  assert.equal(estimate([a, b], sources.slice(0, 1)), 3633)
})

test('RedBear Hub and legacy Seedance budget 30 seconds for a missing or invalid reference duration', () => {
  for (const duration of [0, undefined, NaN, Infinity]) {
    const media = [sources[0], { ...sources[1], duration }]
    for (const route of [code, 'redbearhub-seedance-2-5']) {
      assert.equal(videoReferenceSeconds(route, true, [a, b], media), 30)
    }
    for (const other of ['alibailian-happywan', 'alibailian-happywan-prime']) {
      assert.equal(videoReferenceSeconds(other, true, [a, b, a], media), 3)
    }
  }
  assert.equal(videoReferenceSeconds(code, false, [a], sources), undefined)
  assert.equal(videoReferenceSeconds('dreamkey-seedance-2-5', true, [a], sources), undefined)
})
