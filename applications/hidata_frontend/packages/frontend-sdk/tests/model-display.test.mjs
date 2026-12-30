import test from 'node:test'
import assert from 'node:assert/strict'
import { crbDisplayText, crbSearchTerm, modelDisplayLabel, modelDisplayText, hiModelName } from '../src/model-display.ts'

test('model labels discard old prefixes and preserve custom names', () => {
  for (const [value, expected] of [['gpt-image-2-image-edit', 'Image2'], ['Hi Image2', 'Image2'], ['HiImage2', 'Image2'], ['Hi Hi Image2', 'Image2'], ['Higgsfield', 'Higgsfield'], ['Custom model', 'Custom model'], ['', '']]) {
    assert.equal(modelDisplayLabel(value), expected)
    assert.equal(modelDisplayLabel(expected), expected)
  }
  assert.equal(hiModelName('管理员自定义名称'), '管理员自定义名称')
})
test('historical model mentions are idempotent and preserve failure reasons', () => {
  const text = modelDisplayText('gpt-image-2-image-edit 生成失败：供应商余额不足；Nano Banana 2')
  assert.equal(text, 'Image2 生成失败：供应商余额不足；Nano Banana 2')
  assert.equal(modelDisplayText(text), text)
  assert.equal(modelDisplayText('Hi Image2 · Hi HiSpeed Text'), 'Image2 · www.aicrb.com Text')
})

test('old prefixes and promotional billing suffixes disappear from labels', () => {
  assert.equal(hiModelName('Hi Seedance 2.5 · 特价按次'), 'Seedance 2.5')
  assert.equal(modelDisplayLabel('Seedance 2.5 · 特价按秒'), 'Seedance 2.5')
  assert.equal(hiModelName('MAGI-2 特价按次'), 'MAGI-2')
})

test('CRB replaces legacy provider names across the apps', () => {
  for (const format of [hiModelName, modelDisplayLabel]) {
    assert.equal(format('HiSpeed seedance2.5'), 'www.aicrb.com · seedance2.5')
    assert.equal(format('Hi HiSpeed Text'), 'www.aicrb.com Text')
  }
  assert.equal(modelDisplayLabel('redbearhub-seedance-2-5'), 'www.aicrb.com · seedance2.5')
  assert.equal(modelDisplayLabel('hispeed-seedance-2-5'), 'www.aicrb.com · seedance2.5')
})

test('CRB model labels preserve the model suffix and are searchable by the original code', () => {
  const raw = 'redbearhub-happyhorse-1.1-i2v'
  const label = 'www.aicrb.com · happyhorse-1.1-i2v'
  assert.equal(crbDisplayText(raw), label)
  assert.equal(crbDisplayText(label), label)
  assert.equal(crbSearchTerm(label), raw)
  assert.equal(crbSearchTerm(raw), raw)
  assert.equal(crbSearchTerm('www.aicrb.com'), 'redbearhub')
  assert.equal(modelDisplayText('RedBear Hub 仅支持已上传的素材'), 'www.aicrb.com 仅支持已上传的素材')
  assert.equal(crbDisplayText('hub.redbearai.com'), 'www.aicrb.com')
  assert.equal(crbDisplayText('GitHub / custom-hub'), 'GitHub / custom-hub')
  assert.equal(crbDisplayText(null), '')
})
