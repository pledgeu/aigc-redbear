import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({ '/shared/api/auth': 'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw Error("Unexpected network")}' })
test.after(() => hooks.deregister())
const { createCanvasAudioModelConfig } = await import('../src/features/canvas/model/audio-model-config.ts')
const { getAudioTracks, applyAudioTrack } = await import('../src/features/canvas/model/audio-tracks.ts')
const { modelCodeForUiValue } = await import('../src/entities/generation-model/model/catalog.ts')
const { getGenerationCreditCost } = await import('../src/features/generation-task/model/pricing.ts')

test('retail display charges one generation job, even though supplier cost needs a live quote', () => {
  for (const [price, points] of [['1.20',120],['1.50',150]] as const) {
    assert.equal(getGenerationCreditCost('music','Suno 音乐','',undefined,0,{
      pricingConfig: { quote_rule:{ strategy:'provider_quote' }, sale_rule:{ mode:'fixed',unit_price_cny:price } }
    }),points)
  }
})

test('music model switching removes TTS parameters and keeps saved old voices working', () => {
  const config = createCanvasAudioModelConfig({ value: [] })
  const node: any = { type: 'music', config: { model: 'Suno 音乐', speaker: 'old', speed: 2, provider_options: { count: 3 } } }
  assert.equal(modelCodeForUiValue(node.config.model), 'suno-music')
  config.applyAudioModelConfig(node, true)
  assert.equal(node.config.music_mode, 'song')
  assert.equal(node.config.provider_options, undefined)
  assert.equal(node.config.speaker, undefined)
  node.config.model = 'speech-2.8-hd'
  config.applyAudioModelConfig(node, true)
  assert.ok(node.config.speaker)
  assert.equal(node.config.music_mode, undefined)
  assert.equal(node.config.speed, node.config.ttsSpeed)
})

for (const protocol of ['native', 'legacy']) test(`${protocol}: both delivered songs remain selectable and downloadable after saving`, () => {
  const tracks = [1,2].map(i => ({ public_url: `/api/upload/content/${i}`, output_type: 'audio', file_name: `song-${i}.mp3` }))
  const node: any = { type: 'music', outputUrl: tracks[0]!.public_url, outputs: protocol === 'native' ? tracks : { audios: tracks, audio_url: tracks[0]!.public_url }, data: {}, taskId: 'unchanged-task' }
  assert.equal(getAudioTracks(node).length,2)
  assert.equal(applyAudioTrack(node, tracks[1]!.public_url), true)
  assert.equal(node.data.src,tracks[1]!.public_url)
  assert.equal(node.data.fileName,'song-2.mp3')
  assert.equal(node.taskId,'unchanged-task')
  const reloaded = JSON.parse(JSON.stringify(node))
  assert.equal(getAudioTracks(reloaded).length,2)
  assert.equal(applyAudioTrack(reloaded,tracks[0]!.public_url),true)
  assert.equal(applyAudioTrack(reloaded,'https://unrelated.invalid/a.mp3'),false)
})

test('old single audio nodes remain playable without a track selector', () => {
  const node: any = { outputUrl:'/legacy.mp3', outputs:{ audio_url:'/legacy.mp3' } }
  assert.equal(getAudioTracks(node).length,1)
  assert.equal(getAudioTracks(node)[0]?.url,'/legacy.mp3')
})
