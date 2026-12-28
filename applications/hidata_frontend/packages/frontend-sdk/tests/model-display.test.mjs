import test from 'node:test'
import assert from 'node:assert/strict'
import { modelDisplayLabel, modelDisplayText, hiModelName } from '../src/model-display.ts'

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
  assert.equal(modelDisplayText('Hi Image2 · Hi HiSpeed Text'), 'Image2 · RedBear Hub Text')
})

test('old prefixes and promotional billing suffixes disappear from labels', () => {
  assert.equal(hiModelName('Hi Seedance 2.5 · 特价按次'), 'Seedance 2.5')
  assert.equal(modelDisplayLabel('Seedance 2.5 · 特价按秒'), 'Seedance 2.5')
  assert.equal(hiModelName('MAGI-2 特价按次'), 'MAGI-2')
})

test('RedBear Hub replaces legacy provider names in the admin console', () => {
  for (const format of [hiModelName, modelDisplayLabel]) {
    assert.equal(format('HiSpeed seedance2.5'), 'RedBear Hub seedance2.5')
    assert.equal(format('Hi HiSpeed Text'), 'RedBear Hub Text')
  }
  assert.equal(modelDisplayLabel('redbearhub-seedance-2-5'), 'RedBear Hub seedance2.5')
  assert.equal(modelDisplayLabel('hispeed-seedance-2-5'), 'RedBear Hub seedance2.5')
})
