import assert from 'node:assert/strict'
import test from 'node:test'
import {
  filterModelPickerValues,
  modelCodeForUiValue,
  modelDisplayName,
  modelPickerValueForUiValue,
  type EnabledModel
} from '../src/entities/generation-model/model/catalog.ts'
import {
  getSupportedVideoGenerationModes,
  imageModelOptions,
  videoModelOptions,
  videoModelCapabilities
} from '../src/features/canvas/model/generation-catalog.ts'

const entries = [
  ['Grok Image（WaveSpeed）', 'ws-grok-image', 'image'],
  ['Grok Image Quality（WaveSpeed）', 'ws-grok-image-quality', 'image'],
  ['Grok Video（WaveSpeed）', 'ws-grok-video', 'video']
] as const

test('WaveSpeed entries stay distinct and require the user-visible server catalog', () => {
  const models: EnabledModel[] = entries.map(([name, code, model_type], index) => ({
    id: index + 1, name, code, model_type, default_params: {}, pricing_config: {},
    input_types: ['text', 'image'], output_types: [model_type], capabilities: {},
    provider: { id: 2, code: 'wavespeed', name: 'WaveSpeed' }
  }))
  const options = [...imageModelOptions, ...videoModelOptions]
  for (const [name, code] of entries) {
    assert.ok(options.includes(name))
    assert.equal(modelCodeForUiValue(name), code)
    assert.equal(modelPickerValueForUiValue(code), name)
    assert.equal(modelDisplayName(models, name), name.replace('（WaveSpeed）', ''))
    assert.ok(filterModelPickerValues(options, models).includes(name))
    assert.ok(!filterModelPickerValues(options, []).includes(name))
    assert.ok(!filterModelPickerValues(options, models.map(model => ({ ...model, is_hidden: true }))).includes(name))
  }
  assert.equal(modelCodeForUiValue('Grok Image'), 'grok-image')
  assert.equal(modelCodeForUiValue('Grok Video'), 'grok-video')
})

test('WaveSpeed video offers the documented durations and excludes end frames/edit/extend', () => {
  assert.deepEqual(videoModelCapabilities['Grok Video（WaveSpeed）'].durations, [6, 10])
  const modes = getSupportedVideoGenerationModes('Grok Video（WaveSpeed）', 'ws-grok-video', [
    'text_to_video', 'image_to_video', 'reference_to_video'
  ])
  assert.ok(modes.includes('text_to_video'))
  assert.ok(modes.includes('first_frame'))
  assert.ok(modes.includes('omni_reference'))
  assert.ok(!modes.includes('first_last'))
  assert.ok(!modes.includes('video_edit'))
  assert.ok(!modes.includes('video_extend'))
})
