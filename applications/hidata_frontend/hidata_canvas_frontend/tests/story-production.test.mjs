import assert from 'node:assert/strict'
import test from 'node:test'
import { createStoryProductionController, parseStoryPlan } from '../src/features/canvas/model/story-production.ts'

const options = { script: '小满在沙漠看罗盘。', style: '3D', ratio: '16:9', maxShots: 2, textModel: 'text', imageModel: 'image', videoModel: 'video', imageResolution: '2k', videoResolution: '720p', durations: [6], videos: true }
const plan = { title: '沙海', characters: [{ id: 'c1', name: '小满', appearance: '蓝围巾，白色探险服' }], scenes: [{ id: 's1', name: '沙漠', description: '落日沙丘' }], shots: [1, 2].map(i => ({ id: `sh${i}`, title: `镜头${i}`, duration: 6, camera: '低机位35mm', description: '手持正常大小罗盘', character_ids: ['c1'], scene_id: 's1', image_prompt: '罗盘在手中', video_prompt: '指针转动后停止' })) }
function harness() {
  let sequence = 0, active = true
  const createNode = (type, x, y, extra = {}) => ({ id: `n${sequence++}`, type, x, y, status: 'idle', name: type, inputs: {}, outputs: {}, config: {}, data: {}, ...extra })
  const root = createNode('text', 0, 0, { config: { output_mode: 'story_production' } })
  const nodes = [root], edges = [], submitted = []
  let beforeGenerate = () => {}
  const controller = createStoryProductionController({ nodes: () => nodes, edges: () => edges, createNode, save() {},
    // A cloud acknowledgement reconciles data objects while paid requests are in flight.
    flush: async () => { nodes.forEach(node => { node.data = structuredClone(node.data) }) }, active: () => active,
    generate: async id => {
      const node = nodes.find(n => n.id === id)
      submitted.push(node.data.storyKey)
      for (const edge of edges.filter(e => e.target === id)) assert.equal(nodes.find(n => n.id === edge.source).status, 'succeeded')
      await beforeGenerate(node)
      node.status = 'succeeded'
      if (node.type === 'text') { node.outputText = JSON.stringify(plan); node.outputs.output = node.outputText }
      else { node.outputUrl = `/api/upload/content/${id}`; node.outputs[`${node.type}_url`] = node.outputUrl }
    }
  })
  return { root, nodes, edges, submitted, controller, before: fn => { beforeGenerate = fn }, leave: () => { active = false } }
}
test('builds the complete dependency graph and reuses successful nodes on resume', async () => {
  const h = harness()
  await h.controller.run(h.root, options)
  assert.equal(h.root.data.storyProduction.status, 'succeeded')
  assert.equal(h.root.data.storyProduction.completed, 10)
  assert.equal(h.submitted.length, 10)
  const byKey = key => h.nodes.find(n => n.data.storyKey === key)
  const sources = node => h.edges.filter(e => e.target === node.id).map(e => h.nodes.find(n => n.id === e.source).data.storyKey)
  assert.deepEqual(sources(byKey('views:c1')), ['appearance:c1'])
  assert.deepEqual(sources(byKey('frame:sh1')), ['views:c1', 'scene:s1', 'camera:sh1'])
  assert.deepEqual(sources(byKey('video:sh1')), ['frame:sh1'])
  assert.equal(byKey('video:sh1').config.generation_mode, 'first_frame')
  assert.equal(byKey('video:sh1').config.duration, 6)
  assert.match(byKey('table').outputText, /角色造型锚点/)
  assert.match(byKey('table').outputText, /场景锚点/)
  assert.match(byKey('table').outputText, /逐镜提示词/)
  byKey('table').outputText = '用户修订后的分镜表'
  const count = h.nodes.length
  h.root.data.storyProduction.options = Object.fromEntries(Object.entries(h.root.data.storyProduction.options).reverse())
  await h.controller.run(h.root, options)
  assert.equal(h.submitted.length, 10)
  assert.equal(h.nodes.length, count)
  assert.equal(byKey('table').outputText, '用户修订后的分镜表')
})
test('a failed pair stops downstream charges; resume retries only the failed node', async () => {
  const h = harness()
  h.before(node => { if (node.data.storyKey === 'camera:sh1') { node.status = 'failed'; throw new Error('provider unavailable') } })
  await h.controller.run(h.root, options)
  assert.equal(h.root.data.storyProduction.status, 'failed')
  assert.ok(!h.submitted.some(key => key.startsWith('frame:')))
  h.before(() => {})
  await h.controller.run(h.root, options)
  assert.equal(h.root.data.storyProduction.status, 'succeeded')
  assert.equal(h.submitted.filter(key => key === 'appearance:c1').length, 1)
  assert.equal(h.submitted.filter(key => key === 'camera:sh1').length, 2)
  assert.equal(h.submitted.filter(key => key === 'camera:sh2').length, 1)
})
test('stopping or leaving the canvas prevents the next stage from submitting', async () => {
  for (const action of ['stop', 'leave']) {
    const h = harness()
    h.before(node => { if (node.type === 'text') action === 'stop' ? h.controller.stop(h.root) : h.leave() })
    await h.controller.run(h.root, options)
    assert.deepEqual(h.submitted, ['plan'])
  }
})
test('invalid references, unsupported durations and excess shots are rejected before media generation', () => {
  const changed = structuredClone(plan)
  changed.shots[0].scene_id = 'missing'
  assert.throws(() => parseStoryPlan(JSON.stringify(changed), options), /不存在/)
  assert.throws(() => parseStoryPlan(JSON.stringify(plan), { ...options, durations: [5] }), /时长/)
  assert.throws(() => parseStoryPlan(JSON.stringify(plan), { ...options, maxShots: 1 }), /数量/)
  assert.equal(parseStoryPlan('```json\n' + JSON.stringify(plan) + '\n```', options).shots.length, 2)
})

test('quotes planning and pending media independently with catalog rates and actual shot inputs', async () => {
  const { estimateStoryProduction } = await import('../src/features/canvas/model/story-production-cost.ts')
  const { getPlannerCreditCost } = await import('../src/features/generation-task/model/pricing.ts')
  const fixed = price => ({ quote_rule: { strategy: 'fixed', price } })
  const models = [
    { code: 'text', pricing_config: { ...fixed(.1), sale_rule: { mode: 'fixed', unit_price_cny: 9 } } },
    { code: 'image', pricing_config: fixed(.2) },
    { code: 'video', pricing_config: { quote_rule: { strategy: 'video_duration', price_per_second: { '720p': '.5' } } } }
  ].map(m => ({ ...m, model_type: m.code, capabilities: {} }))
  const quote = (opts, plan, nodes) => estimateStoryProduction(opts, models, null, plan, nodes)
  assert.deepEqual(quote(options), { parsing: 20, generation: 1480, total: 1500 })
  assert.deepEqual(quote({ ...options, videos: false }), { parsing: 20, generation: 280, total: 300 })
  const h = harness()
  await h.controller.run(h.root, options)
  assert.deepEqual(quote(options, plan, h.nodes), { parsing: 0, generation: 0, total: 0 })
  const video = h.nodes.find(n => n.data?.storyKey === 'video:sh2')
  video.status = 'failed'
  video.config.duration = 3
  assert.deepEqual(quote(options, plan, h.nodes), { parsing: 0, generation: 300, total: 300 })
  video.status = 'running'
  assert.equal(quote(options, plan, h.nodes).total, 0)
  const usd = { currency: 'USD', quote_rule: { strategy: 'token', input_per_million: '10', output_per_million: '50' } }
  assert.equal(getPlannerCreditCost(usd, { usd_cny_rate: '7', point_value_cny: '.01', target_margin_rate: '.8' }, '片🎬', 16000), 1121)
  assert.equal(getPlannerCreditCost({}, null, '剧本', 100), null)
})

test('uses distinct image routes and charges only the references on each shot', async () => {
  const { estimateStoryProduction } = await import('../src/features/canvas/model/story-production-cost.ts')
  const makeModel = (code, mode, unit) => ({ code, model_type: 'image', capabilities: { modes: [mode] },
    pricing_config: { quote_rule: { strategy: 'image', price_matrix: { default: { default: unit } },
      included_input_count: 1, additional_input_price: '.05' } } })
  const models = [makeModel('gpt-image-2-text-to-image', 'text_to_image', '.1'),
    makeModel('gpt-image-2-image-edit', 'image_edit', '.2')]
  const specific = { ...plan, shots: [plan.shots[0], { ...plan.shots[1], character_ids: [] }] }
  const cost = estimateStoryProduction({ ...options, imageModel: models[1].code, videos: false }, models, null, specific)
  // Four unreferenced images, one view, then one three-reference and one two-reference frame.
  assert.deepEqual(cost, { parsing: null, generation: 4 * 20 + 40 + 60 + 50, total: null })
})
