import assert from 'node:assert/strict'
import test from 'node:test'
import { applyCameraSettings, cameraFields, cameraInstruction, defaultCameraSettings, rememberedCameraSettings, emptyCameraSettings, readCameraSettings } from '../src/features/canvas/model/camera-settings.ts'

test('each optional setting survives a prompt save and reopen', () => {
  for (const { key, options } of cameraFields) {
    for (const option of options) {
      const settings = { ...emptyCameraSettings(), [key]: option }
      const text = applyCameraSettings('', settings)
      assert.deepEqual(readCameraSettings(text), settings)
      assert.ok(text.includes(option))
      assert.equal(applyCameraSettings(text, settings), text)
    }
  }
})

test('change and clear only the generated camera line, preserving motion and free text', () => {
  const original = '@{指令:运镜:镜头跟随拍摄}\n主角走进拱廊。\n摄影设定：我的自由描述。'
  const first = { body: 'ARRI ALEXA 35', lens: '微距镜头', focal: '35 mm', aperture: 'f/4' }
  const edited = { ...first, focal: '85 mm' }
  const text = applyCameraSettings(applyCameraSettings(original, first), edited)
  assert.equal(text, original + '\n' + cameraInstruction(edited))
  assert.deepEqual(readCameraSettings(text), edited)
  assert.equal(applyCameraSettings(text, emptyCameraSettings()), original)
  assert.equal(readCameraSettings(original), undefined)
})

test('typing a scene after the generated sentence keeps it editable when changing or clearing settings', () => {
  const settings = { ...emptyCameraSettings(), focal: '35 mm' }
  const prompt = applyCameraSettings('', settings) + '雨停了。'
  assert.deepEqual(readCameraSettings(prompt), settings)
  assert.equal(applyCameraSettings(prompt, { ...settings, focal: '85 mm' }), '摄影设定：焦距 85 mm。雨停了。')
  assert.equal(applyCameraSettings(prompt, emptyCameraSettings()), '雨停了。')
})

test('disabling removes all camera sentences while retaining adjacent scene text and motion', () => {
  const scene = '码头灯光。'
  const tag = '@{指令:运镜:镜头跟随拍摄}'
  const line = cameraInstruction(defaultCameraSettings)
  const pasted = [tag, scene + line + '海风吹起。', line].join('\n')
  const off = applyCameraSettings(pasted, emptyCameraSettings())
  assert.equal(off, tag + '\n' + scene + '海风吹起。')
  assert.equal(readCameraSettings(off), undefined)
  const on = applyCameraSettings(off, rememberedCameraSettings(defaultCameraSettings))
  assert.deepEqual(readCameraSettings(on), defaultCameraSettings)
})

test('disabled selections restore old partial settings and ignore malformed stored values', () => {
  const partial = { ...emptyCameraSettings(), lens: '微距镜头' }
  assert.deepEqual(rememberedCameraSettings(partial), partial)
  assert.deepEqual(rememberedCameraSettings({ body: 88 }), defaultCameraSettings)
  assert.equal(readCameraSettings('海港'), undefined)
})
