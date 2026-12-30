import assert from 'node:assert/strict'
import test from 'node:test'
import { fetchVideoPrices, groupVideoPrices } from '../src/pages/models/video-prices.ts'

const models = [
  { code: 'redbearhub-happywan', name: 'HappyWan', model_type: 'video' },
  { code: 'redbearhub-seedance2.5', name: 'Seedance 2.5', model_type: 'video' },
  { code: 'redbearhub-seedance2.5-s', name: 'Seedance 2.5 S', model_type: 'video' },
  { code: 'redbearhub-qwen3.6-flash', name: 'Qwen 3.6 Flash', model_type: 'text' },
]
const seconds = {
  code: models[0].code, unit: 'second', resolution: '480p',
  text: '0.234', image: '0.234', video: '0.234', input_video: '0.234',
}
const tokens = {
  code: models[1].code, unit: 'million_tokens', resolution: '1080p',
  text: '61.599999', image: '61.599999', video: '36.8', input_video: null,
}
const other = { ...seconds, resolution: '720p', text: '0.468', image: '0.468', video: '0.468', input_video: '0.468' }

test('public video rates are read-only, preserve terminal precision and may have no points conversion', async t => {
  const response = { items: [tokens, seconds], point_value_cny: null }
  const request = t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/ai/video-prices')
    assert.equal(options.credentials, 'omit')
    assert.equal(options.method ?? 'GET', 'GET')
    return Response.json(response)
  })
  assert.deepEqual(await fetchVideoPrices(), response)
  request.mock.mockImplementation(async () => Response.json({ items: [], point_value_cny: '0.01' }))
  assert.deepEqual(await fetchVideoPrices(), { items: [], point_value_cny: '0.01' })
})

test('invalid, ambiguous or unavailable video pricing cannot be displayed as free', async t => {
  const request = t.mock.method(globalThis, 'fetch', async () => Response.json({}, { status: 503 }))
  await assert.rejects(fetchVideoPrices(), /无法加载/)
  for (const items of [
    [seconds, seconds], [{ ...seconds, unit: 'points' }], [{ ...seconds, text: -1 }],
    [{ ...seconds, input_video: 'NaN' }], [{ ...seconds, resolution: '' }],
    [{ ...tokens, text: null, image: null, video: null }],
  ]) {
    request.mock.mockImplementation(async () => Response.json({ items, point_value_cny: '0.01' }))
    await assert.rejects(fetchVideoPrices(), /不完整/)
  }
})

test('only priced public videos match exact codes, in catalog and resolution order', () => {
  const rows = [other, tokens, seconds, { ...seconds, code: models[3].code }]
  const groups = groupVideoPrices(models, rows)
  assert.deepEqual(groups.map(group => group.model.code), [models[0].code, models[1].code])
  assert.deepEqual(groups[0].rates, [seconds, other])
  assert.deepEqual(groups[1].rates, [tokens])
  assert.deepEqual(groupVideoPrices(models.slice(2), rows), [])
  assert.deepEqual(groupVideoPrices(models, []), [])
})

test('render the comparison, filter by unit or resolution and reset an empty selection', async () => {
  const { JSDOM } = await import('jsdom')
  const dom = new JSDOM('<body><div id="app"></div></body>')
  const { window } = dom
  const { document } = window
  Object.assign(globalThis, { window, document, SVGElement: window.SVGElement, Element: window.Element })
  const vue = await import('vue')
  const { readFileSync } = await import('node:fs')
  const { parse, compileScript } = await import('@vue/compiler-sfc')
  const { default: ts } = await import('typescript')
  const prices = await import('../src/pages/models/video-prices.ts')
  const modelDisplay = await import('@hidata/frontend-sdk/model-display')
  const source = readFileSync(new URL('../src/pages/models/VideoPriceComparison.vue', import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const script = compileScript(descriptor, { id: 'video-prices', inlineTemplate: true }).content
  const { outputText } = ts.transpileModule(script, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  })
  const exports = {}
  const modules = { vue, './video-prices': prices, '@hidata/frontend-sdk/model-display': modelDisplay }
  new Function('require', 'exports', outputText)(key => modules[key], exports)
  const app = vue.createApp(exports.default, {
    groups: groupVideoPrices(models, [tokens, seconds, other]), pointValue: '0.01',
  })
  try {
    app.mount('#app')
    const tables = () => [...document.querySelectorAll('table')]
    const [unit, size] = document.querySelectorAll('select')
    const choose = async (select, value) => {
      select.value = value
      select.dispatchEvent(new window.Event('change'))
      await vue.nextTick()
    }
    assert.equal(tables().length, 2)
    assert.doesNotMatch(document.body.textContent, /redbear\s*hub/i)
    assert.equal(tables()[0].querySelector('code').textContent, 'www.aicrb.com · happywan')
    assert.equal(tables()[1].querySelector('code').textContent, 'www.aicrb.com · seedance2.5')
    assert.match(document.body.textContent, /1 积分 = 0.01 元/)
    assert.match(tables()[0].querySelector('td.extra').textContent, /输入视频加价\s*0.234/)
    assert.match(tables()[1].textContent, /61.599999/)
    assert.doesNotMatch(tables()[1].textContent, /输入视频加价/)
    await choose(unit, 'second')
    assert.equal(tables().length, 1)
    await choose(size, '720p')
    assert.match(tables()[0].textContent, /0.468/)
    assert.doesNotMatch(tables()[0].textContent, /0.234/)
    await choose(unit, 'million_tokens')
    assert.equal(tables().length, 0)
    document.querySelector('button').click()
    await vue.nextTick()
    assert.equal(tables().length, 2)
  } finally {
    app.unmount()
    window.close()
    for (const key of ['window', 'document', 'SVGElement', 'Element']) delete globalThis[key]
  }
})
