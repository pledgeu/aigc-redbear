import assert from 'node:assert/strict'
import test from 'node:test'
import fs from 'node:fs'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({'/shared/api/auth':'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'})
test.after(() => hooks.deregister())
const catalog = await import('../src/entities/generation-model/model/catalog.ts')
const { getSupportedVideoGenerationModes, audioReferenceVideoModels } = await import('../src/features/canvas/model/generation-catalog.ts')
const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')
const models = JSON.parse(fs.readFileSync(new URL('./fixtures/token6688-video.json', import.meta.url), 'utf8'))
for (const model of models) test(`${model.code} discovers server capabilities without inventing frame/edit modes`, () => {
 assert.equal(catalog.modelByUiValue(models, model.name)?.code, model.code)
 assert.equal(catalog.modelPickerValueForUiValue(model.code), model.name)
 const modes = getSupportedVideoGenerationModes(model.name, model.code, model.capabilities.modes)
 assert.equal(modes.includes('first_frame'), model.capabilities.modes.includes('image_to_video'))
 assert.equal(modes.includes('first_last'), model.capabilities.modes.includes('first_last'))
 assert.equal(modes.includes('text_to_video'), model.code !== 'token6688-viduq4')
 assert.equal(modes.includes('director'), model.code === 'token6688-mu-video')
 assert.equal(modes.includes('video_extend'), model.code === 'token6688-mu-video')
 assert.equal(modes.includes('video_edit'), false)
 assert.equal(audioReferenceVideoModels.has(model.name), model.capabilities.max_reference_audios > 0)
 assert.equal(getGenerationCreditCost('video', model.name, '720p', 5), 0)
})
