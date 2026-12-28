import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks()
test.after(() => hooks.deregister())
const { canvasMediaReferenceName, renameCanvasMediaReferences, refreshCanvasMentionNames } = await import(process.env.HIDATA_MEDIA_NAMES || '../src/features/canvas/model/media-names.ts')
const promptModule = process.env.HIDATA_PROMPT_DOCUMENT || '../src/features/canvas/model/prompt-document.ts'
const { buildMentionToken, parseCanvasPrompt } = await import(promptModule)
const node = (id: string, name: string) => ({id, type:'image', name, inputs:{} as Record<string, any>, data:{fileName:'opaque-hash.png'} as Record<string, any>})

test('older authored titles win over object filenames, generic result titles keep filename fallbacks', () => {
  assert.equal(canvasMediaReferenceName(node('source','雪中女主')), '雪中女主')
  assert.equal(canvasMediaReferenceName(node('source','Image')), 'opaque-hash.png')
})

test('rename updates stable node references and drafts while preserving task history, order and unrelated tokens', () => {
  const source = node('source','Image'), other = node('other','另一个人'), target = node('target','Video')
  const old = `镜头1 ${buildMentionToken('image','opaque-hash','source')}，${buildMentionToken('image','another','other')}。`
  target.inputs.prompt = old
  target.data = {promptDraft:old, generationPrompt:old, inheritedTextPrompt:old}
  renameCanvasMediaReferences([source,other,target], new Set(['source']), '红色冬衣女主')
  assert.equal(source.data.fileName, '红色冬衣女主')
  assert.equal(source.name, '红色冬衣女主')
  assert.equal(target.data.generationPrompt, old, 'already submitted execution snapshots remain intact')
  assert.equal(target.data.promptDraft, target.inputs.prompt)
  const parsed = parseCanvasPrompt(target.inputs.prompt, () => undefined)
  assert.equal(parsed.cleanPrompt, '镜头1 @红色冬衣女主，@another。')
  assert.deepEqual(parsed.mentions.map(item => item.nodeId), ['source','other'])
})

test('stale labels in restored prompts resolve the latest authored source name before provider submission', () => {
  const source = node('stable-node','女主走入雪景')
  source.type='video'
  const prompt = `参考${buildMentionToken('video','7f50c_opaque','stable-node')}`
  const parsed = parseCanvasPrompt(refreshCanvasMentionNames(prompt,[source]), () => undefined)
  assert.equal(parsed.cleanPrompt, '参考@女主走入雪景')
  assert.deepEqual(parsed.mentions,[{nodeId:'stable-node',kind:'video',label:'女主走入雪景'}])
})

test('the full supported 48-character authored title reaches the provider prompt', () => {
  const title='女主在雪中穿红色冬衣走向远处木屋'.repeat(3).slice(0,48)
  const source=node('source',title)
  assert.equal(parseCanvasPrompt(refreshCanvasMentionNames(buildMentionToken('image','old','source'),[source]),()=>undefined).cleanPrompt,`@${title}`)
})

test('an older browser can update the title while leaving a stale mediaName behind', () => {
  const source=node('source','2222')
  source.data.mediaName='reference-qa.png'
  assert.equal(canvasMediaReferenceName(source),'2222')
})

test('restored mention chips and their serialized tokens resolve the current source label', async () => {
  const { parseMentionToken } = await import(promptModule)
  const token=buildMentionToken('image','reference-qa.png','source')
  const item=parseMentionToken(token,()=>({type:'image',url:'/api/upload/content/1',label:'2222'}))
  assert.equal(item?.label,'2222')
  assert.equal(item?.token,buildMentionToken('image','2222','source'))
})
