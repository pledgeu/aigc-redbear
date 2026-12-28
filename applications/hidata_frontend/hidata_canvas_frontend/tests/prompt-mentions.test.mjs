import assert from 'node:assert/strict'
import test, { after } from 'node:test'
import { registerHooks } from 'node:module'

const hooks = registerHooks({ resolve(specifier, context, next) {
  if (context.parentURL?.includes('/src/') && specifier.startsWith('.') && !/\.[a-z]+$/.test(specifier)) return next(`${specifier}.ts`, context)
  return next(specifier, context)
} })
after(() => hooks.deregister())
const modules = process.env.HIDATA_PROMPT_DOCUMENT
  ? [process.env.HIDATA_PROMPT_DOCUMENT]
  : ['../src/features/canvas/model/prompt-document.ts', '../../hidata_common_frontend/src/features/canvas-integration/model/prompt-document.ts']

for (const module of modules) {
  const document = await import(module)
  await test(module, async (t) => {

    await t.test('provider prompt retains named @ references throughout the user storyboard', () => {
      const { buildMentionToken: token, parseCanvasPrompt } = document
      const person = token('image', '林晚_冬棉装', 'person')
      const voice = token('audio', '林晚音色', 'voice')
      const room = token('image', '半山木屋内_初见', 'room')
      const prop = token('image', '红软包大前门', 'prop')
      const prompt = `### G4\n出场人物：林晚=${person}\n参考音色：林晚音色=${voice};\n环境参考${room}\n【镜头 1】【00:00 - 00:03.5】\n${person} 拿出${prop}。\n【音频规范】\n无BGM。\n视频时长 16.1 秒\n换场tag：无`
      const result = parseCanvasPrompt(prompt, () => undefined)
      assert.equal(result.cleanPrompt, '### G4\n出场人物：林晚=@林晚_冬棉装\n参考音色：林晚音色=@林晚音色;\n环境参考@半山木屋内_初见\n【镜头 1】【00:00 - 00:03.5】\n@林晚_冬棉装 拿出@红软包大前门。\n【音频规范】\n无BGM。\n视频时长 16.1 秒\n换场tag：无')
      assert.deepEqual(result.mentions.map(m => m.nodeId), ['person', 'voice', 'room', 'person', 'prop'])
    })

    await t.test('reference chips show @ and preserve the existing stored token', () => {
      const token = document.buildMentionToken('video', '参考动作', 'v1')
      const renderer = document.createPromptDocumentRenderer({ resolveMentionItem: () => ({ kind: 'video', label: '参考动作', token }), resolveSkill: () => undefined, selectedSkillToken: () => '' })
      const html = renderer.promptToEditorHtml(token)
      assert.match(html, /<b>@参考动作<\/b>/)
      assert.ok(html.includes(`data-token="${token}"`))
    })

    await t.test('thumbnail insertion works without typing @ and consumes an existing bare @', () => {
      const token = document.buildMentionToken('image', '林晚_冬棉装', 'person')
      for (const prompt of ['出场人物：', '出场人物：@', '出场人物：@@']) {
        const result = document.insertPromptMentionToken(prompt, token, prompt.length, prompt.length)
        assert.equal(result.prompt, `出场人物：${token}`)
        assert.equal(result.cursor, result.prompt.length)
      }
      assert.deepEqual(document.insertPromptMentionToken('环境@半山 拍摄', token, 2, 5), { prompt: `环境${token} 拍摄`, cursor: 2 + token.length })
    })

    await t.test('plain text references and dialogue are preserved, including email and literal @', () => {
      const prompt = '张卫东=@张卫东\n台词："@林晚，过来。"\nuser@example.com'
      assert.equal(document.parseCanvasPrompt(prompt, () => undefined).cleanPrompt, prompt)
      for (const kind of ['image', 'audio', 'video']) {
        assert.equal(document.parseCanvasPrompt(document.buildMentionToken(kind, '@已有前缀', kind), () => undefined).cleanPrompt, '@已有前缀')
      }
    })

    await t.test('commands, skills and escaped labels retain their separate roles', () => {
      const token = document.buildMentionToken('image', '<林晚&人物>', 'image-1')
      const command = document.buildPromptCommandToken('时间', '16.1 S')
      const skill = { id: 'cinema', label: '电影' }
      const prompt = `${document.buildCanvasSkillToken(skill)}${token} ${command}`
      const result = document.parseCanvasPrompt(prompt, id => id === skill.id ? skill : undefined)
      assert.equal(result.cleanPrompt, '@<林晚&人物> 【时长：16.1 S】')
      assert.deepEqual(result.skills, [skill])
      const renderer = document.createPromptDocumentRenderer({ resolveMentionItem: () => ({ kind: 'image', label: '<林晚&人物>', token }), resolveSkill: () => undefined, selectedSkillToken: () => '' })
      assert.match(renderer.promptToEditorHtml(token), /<b>@&lt;林晚&amp;人物&gt;<\/b>/)
    })
  })
}
