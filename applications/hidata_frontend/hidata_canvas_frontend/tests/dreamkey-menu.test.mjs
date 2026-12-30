import assert from 'node:assert/strict'
import test from 'node:test'
import { pathToFileURL } from 'node:url'

const combined = process.env.CANVAS_COMBINED_FRONTEND
const url = combined
  ? pathToFileURL(combined + '/src/features/canvas/model/modelMenu.ts')
  : new URL('../src/features/canvas/model/model-menu.ts', import.meta.url)
const { canvasVideoChoices, createCanvasModelMenu, orderAudioReferenceChoices } = await import(url.href)
const code = 'dreamkey-seedance-2-5'
const hispeed = 'hispeed-seedance-2-5'

test('audio ordering before Canvas visibility filtering keeps compatible routes searchable', () => {
  const others = Array.from({ length: 21 }, (_, i) => 'other-' + i)
  const choices = [...others, code, 'selected']
  const menu = createCanvasModelMenu({
    choices: () => orderAudioReferenceChoices(choices, 'selected'),
    display: value => value, badges: () => [], disabledReason: () => '', close: () => {}
  })
  assert.deepEqual(menu.visiblePromptModelOptions.value.map(item => item.value), ['selected', code, ...others.slice(0, 18)])
  menu.modelSearchQuery.value = 'Dream Key'
  assert.deepEqual(menu.visiblePromptModelOptions.value.map(item => item.value), [code])
  assert.deepEqual(choices, [...others, code, 'selected'])
  assert.deepEqual(orderAudioReferenceChoices(choices, code), [code, ...others, 'selected'])
})

test('ordering cannot restore missing or incompatible routes', () => {
  assert.deepEqual(orderAudioReferenceChoices(['other'], code), ['other'])
  assert.deepEqual(orderAudioReferenceChoices(['other', code], 'missing'), [code, 'other'])
  assert.deepEqual(orderAudioReferenceChoices([], code), [])
})

test('audio ordering preserves HiSpeed and DreamKey identities for saved nodes', () => {
  const others = Array.from({ length: 21 }, (_, i) => 'other-' + i)
  const choices = [...others, code, hispeed]
  assert.deepEqual(orderAudioReferenceChoices(choices, hispeed), [hispeed, code, ...others])
  assert.deepEqual(orderAudioReferenceChoices(choices, code), [code, hispeed, ...others])
  assert.deepEqual(orderAudioReferenceChoices([code], hispeed), [code])
})

const hidden = [code, 'jinchuan-seedance-2-5', 'xiaojuzi-seedance-2-5-480p-a1', 'xiaojuzi-seedance-2-5-stable']
const kept = [
  'token6688-seedance-2-5-promo', 'token6688-seedance-2-5-special',
  'token6688-stable-seedance-2-5-special', 'token6688-stable-seedance-2-5-special-flash'
]

test('Canvas filters before search and paging, with RedBear Hub first even on old audio drafts', () => {
  const hub = 'redbearhub-seedance-2-5'
  const others = Array.from({ length: 22 }, (_, i) => 'other-' + i)
  const choices = Object.freeze([...others, ...hidden, ...kept, hub])
  const menu = createCanvasModelMenu({
    choices: () => canvasVideoChoices(orderAudioReferenceChoices(choices, code), value => value),
    display: value => value, badges: () => [], disabledReason: () => '', close: () => {}
  })
  assert.equal(menu.visiblePromptModelOptions.value.length, 20)
  assert.equal(menu.visiblePromptModelOptions.value[0].value, hub)
  assert.equal(menu.promptModelOptions.value.length, choices.length - hidden.length)
  menu.modelSearchQuery.value = 'Seedance 2-5'
  assert.deepEqual(menu.promptModelOptions.value.map(item => item.value), [hub, ...kept])
  for (const value of hidden) {
    menu.modelSearchQuery.value = value
    assert.deepEqual(menu.visiblePromptModelOptions.value, [])
  }
})

test('a CRB code copied from the price list finds the named canvas option', () => {
  const route = 'redbearhub-happyhorse-1.1-i2v'
  const label = 'HappyHorse 1.1 图生视频'
  const menu = createCanvasModelMenu({
    choices: () => [route, 'other'],
    display: value => value === route ? label : value,
    badges: () => [], disabledReason: () => '', close: () => {}
  })
  for (const query of ['www.aicrb.com · happyhorse-1.1-i2v', route, label]) {
    menu.modelSearchQuery.value = query
    assert.deepEqual(menu.visiblePromptModelOptions.value.map(item => item.value), [route])
    assert.equal(menu.visiblePromptModelOptions.value[0].label, label)
  }
})

test('Canvas uses model codes for story and picker entries without adding missing options', () => {
  const rows = [...kept, ...hidden, hispeed].map(code => ({ code, name: 'same display label' }))
  assert.deepEqual(canvasVideoChoices(rows, row => row.code), [rows.at(-1), ...rows.slice(0, kept.length)])
  assert.deepEqual(canvasVideoChoices(rows.slice(0, -1), row => row.code), rows.slice(0, kept.length))
  const codes = { old: code, pinned: hispeed }
  const resolve = value => codes[value] ?? value
  assert.deepEqual(canvasVideoChoices(['video', 'old', 'pinned', 'other'], resolve), ['pinned', 'video', 'other'])
  assert.deepEqual(canvasVideoChoices(['old'], resolve), [])
})
