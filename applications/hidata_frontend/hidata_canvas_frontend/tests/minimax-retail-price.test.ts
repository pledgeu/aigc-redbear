import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks()
test.after(() => hooks.deregister())
const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')
const config = {
  currency: 'CNY', cost_basis: 'list',
  quote_rule: { strategy: 'video_duration', price_per_second: { '768p': '.104' }, default_resolution: '768p', resolution_parameter: 'resolution', request_duration_field: 'duration', bill_output_duration: true },
  sale_rule: { mode: 'fixed', billing_unit: 'second', unit_price_cny: '.17' },
}
for (const seconds of [4,5,10,15]) test(`MiniMax ${seconds}s costs ${seconds*17} points`, () => {
  assert.equal(getGenerationCreditCost('video','MiniMax H3','768p',seconds,0,{pricingConfig:config}),seconds*17)
})
test('legacy fixed-video price remains per output', () => {
  assert.equal(getGenerationCreditCost('video','MiniMax H3','768p',15,0,{pricingConfig:{...config,sale_rule:{mode:'fixed',unit_price_cny:'.17'}}}),17)
})
