import assert from 'node:assert/strict'
import test from 'node:test'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks()
test.after(() => hooks.deregister())
const { createCanvasModelParameters } = await import('../src/features/canvas/model/model-parameters.ts')
const { filterModelParameters } = await import('../src/entities/generation-model/model/catalog.ts')
const models = ref<any[]>([
  { code: 'gpt-image-2-5-text-to-image', name: 'Image2.5', capabilities: { qualities: ['low', 'medium', 'high'], resolutions: ['1k', '2k'], parameters: ['quality', 'size'] } },
  { code: 'nano-banana-2-text-to-image', name: 'Nano Banana 2', capabilities: { qualities: null, resolutions: ['1k', '2k'] } },
])
const controls = createCanvasModelParameters({ enabledModels: models, getVideoReferenceItems: () => [], getEffectiveVideoInputUrls: () => [], getVideoEffectiveMode: () => '', normalizeReferences: () => [] })

test('Image2.5 quality choices survive normalization and payload filtering', () => {
  for (const quality of ['low', 'medium']) {
    const node: any = { type: 'image', config: { model: 'gpt-image-2-5-text-to-image', quality, resolution: '2k' } }
    assert.ok(controls.getNodeQualityOptions(node).includes(quality))
    controls.ensureCompatibleNodeResolution(node)
    assert.equal(node.config.quality, quality)
    assert.equal(filterModelParameters(models.value, node.config.model, node.config).quality, quality)
  }
})

test('switching to Nano Banana removes incompatible quality', () => {
  const node: any = { type: 'image', config: { model: 'nano-banana-2-text-to-image', quality: 'low' } }
  controls.ensureCompatibleNodeResolution(node)
  assert.equal(node.config.quality, undefined)
  assert.deepEqual(controls.getNodeQualityOptions(node), [])
})

test('Image2.6 uses the correct route for GIF with and without references', async () => {
  const { imageRuntimeModelForUiValue } = await import('../src/entities/generation-model/model/catalog.ts')
  for (const [suffix, mode] of [['text-to-image', 'text_to_image'], ['image-edit', 'image_edit']]) {
    models.value.push({
      code: 'gpt-image-2-6-' + suffix, model_type: 'image',
      capabilities: { modes: [mode], output_formats: ['png', 'gif'], parameters: ['output_format'] }
    })
  }
  const node: any = { type: 'image', inputs: {}, config: { model: 'Image2.6', output_format: 'gif' } }
  for (const hasImage of [false, true]) {
    const code = imageRuntimeModelForUiValue(models.value, node.config.model, hasImage)
    assert.equal(code, hasImage ? 'gpt-image-2-6-image-edit' : 'gpt-image-2-6-text-to-image')
    assert.ok(controls.getImageOutputFormats(node).includes('gif'))
    assert.equal(filterModelParameters(models.value, code!, node.config).output_format, 'gif')
  }
  node.config.model = 'Image2.5'
  controls.ensureCompatibleNodeResolution(node)
  assert.equal(node.config.output_format, undefined)
})

test('sticker price adds exactly forty and both formats survive opaque URLs and version selection', async () => {
  const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')
  const { getNodeCanvasThumbnailUrl, mediaFileExtension } = await import('../src/features/canvas/model/media-presentation.ts')
  const { getCanvasResultImageOutputs } = await import('../src/features/canvas/model/generation-result.ts')
  for (const model of ['Image2.6', 'Image2.6 edit']) {
    const price = (fmt: string) => getGenerationCreditCost('image', model, '1k', undefined, 1, { params: { output_format: fmt } })
    assert.equal(price('gif'), price('png') + 40)
  }
  const items = ['animation', 'cover'].map((role, i) => ({
    public_url: '/api/upload/content/' + i, metadata: { sticker_role: role, output_format: i ? 'png' : 'gif', provider_metadata: { output_format: 'gif' } }
  }))
  const [animation, cover] = getCanvasResultImageOutputs({ outputs: { ...items[0], items } })
  for (const selection of [cover!, animation!]) assert.equal(selection.output.sticker_files.length, 2)
  const node: any = { type: 'image', outputUrl: animation!.url, outputs: animation!.output }
  assert.equal(getNodeCanvasThumbnailUrl(node), animation!.url)
  assert.equal(mediaFileExtension({ ...node, outputs: cover!.output }, cover!.url), 'png')
})
