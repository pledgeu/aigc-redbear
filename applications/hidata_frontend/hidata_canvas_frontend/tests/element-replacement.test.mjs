import test from 'node:test'
import assert from 'node:assert/strict'
import { buildReplacementGeneration, defaultReplacementModel, replacementDraft, replacementEstimate, replacementModels, replacementModelSettings, replacementOutputOptions, removeReplacementImage, replacementExample, replacementError } from '../src/features/canvas/model/element-replacement.ts'
const seedance = { code: 'doubao-seedance-2-5', model_type: 'video', capabilities: { modes: ['video_to_video', 'reference_to_video'], max_reference_images: 30, durations: Array.from({ length: 27 }, (_, i) => i + 4), max_input_video_duration_seconds: 30, resolutions: ['720p', '1080p'], ratios: ['16:9', '9:16', '1:1'] } }
const minimax = { ...seedance, code: 'minimax-h3', capabilities: { ...seedance.capabilities, max_reference_images: 9, durations: [4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15], resolutions: ['768p', '2k'] } }
const models = [seedance, minimax]
const draft = () => ({ mode: 'replace', model: seedance.code, resolution: '720p', video: { url: 'https://example.com/source.mp4', name: '原片', duration: 9, width: 650, height: 1414 }, images: Array.from({ length: 30 }, (_, i) => ({ url: `https://example.com/${i}.png`, name: `素材${i}` })), prompt: '把帽子换成图片1，把衣服换成图片30' })
test('Seedance replacement preserves all 30 ordered references and original video', () => {
  const spec = buildReplacementGeneration(draft(), models)
  assert.equal(spec.inputs.reference_images.length, 30)
  assert.equal(spec.data.manualReferenceAssets.length, 30)
  assert.equal(spec.inputs.reference_images[29], 'https://example.com/29.png')
  assert.equal(spec.config.generation_mode, 'video_edit')
  assert.equal(spec.config.ratio, '9:16')
  assert.equal(spec.config.duration, 9)
  assert.deepEqual(spec.inputs.video_urls, ['https://example.com/source.mp4'])
  assert.match(spec.inputs.prompt, /其余人物、背景/)
  const restored = JSON.parse(JSON.stringify(spec.data.elementReplacementSource))
  assert.deepEqual(buildReplacementGeneration(restored, models), spec)
})
test('motion transfer uses multimodal mode; H3 uses its actual resolution and image limit', () => {
  const d = { ...draft(), mode: 'motion', model: minimax.code, resolution: '768p', images: draft().images.slice(0, 2), prompt: '人物换成图片1，场景换成图片2' }
  const spec = buildReplacementGeneration(d, models)
  assert.equal(spec.config.generation_mode, 'omni_reference')
  assert.equal(spec.config.resolution, '768p')
  assert.match(spec.inputs.prompt, /动作迁移/)
  assert.equal(spec.inputs.reference_image_roles.every(item => item.role === 'reference_image'), true)
  assert.match(replacementError({ ...d, images: draft().images }, models), /9 张/)
})
test('MiniMax four-outfit edit keeps the user sequence distinct from upload order', () => {
  const d = { ...draft(), model: minimax.code, resolution: '768p', images: draft().images.slice(0, 4),
    prompt: '将视频中人物按照换装顺序依次换成图片3然后图片1然后图片4然后图片2' }
  const spec = buildReplacementGeneration(d, models)
  assert.ok(spec.inputs.prompt.startsWith('用户编辑要求：\n' + d.prompt))
  for (let i = 1; i <= 4; i++) assert.ok(spec.inputs.prompt.includes(`图片${i}＝<Picture ${i}>`))
  assert.match(spec.inputs.prompt, /<Video 1>/)
  assert.match(spec.inputs.prompt, /穿上对应参考图中的款式/)
  assert.deepEqual(spec.inputs.reference_images, d.images.map(image => image.url))
  assert.equal(spec.config.generation_mode, 'omni_reference')
  assert.match(replacementExample(d), /图片1、图片2、图片3、图片4/)
})
test('removing an image remaps legacy mentions atomically and blocks a deleted reference after reload', () => {
  const d = { ...draft(), prompt: '图片 2 → 图片10 → 图片2 → 图片1' }
  const edited = { ...d, ...removeReplacementImage(d, 1) }
  assert.equal(edited.prompt, '【图片已移除】 → 图片9 → 【图片已移除】 → 图片1')
  assert.equal(edited.images[8].url, d.images[9].url)
  assert.match(replacementError(JSON.parse(JSON.stringify(edited)), models), /已移除/)
  assert.equal(replacementError({ ...edited, prompt: '图片9 → 图片1' }, models), '')
})
test('reject missing metadata, unsupported durations, unavailable models and dangling image numbers', () => {
  const d = draft()
  for (const [patch, message] of [
    [{ video: undefined }, /参考视频/],
    [{ video: { ...d.video, duration: NaN } }, /读取视频时长/],
    [{ video: { ...d.video, duration: 31 } }, /4–30/],
    [{ images: d.images.slice(0, 1) }, /图片编号不存在/],
    [{ model: 'unavailable' }, /未启用/],
    [{ resolution: '2k' }, /分辨率/],
  ]) assert.throws(() => buildReplacementGeneration({ ...d, ...patch }, models), message)
})

test('canvas resolver and run payload retain 30 references, roles and the video edge after restore', async () => {
  const { createServer } = await import('vite')
  const server = await createServer({ root: new URL('..', import.meta.url).pathname, configFile: false, envDir: false, appType: 'custom', optimizeDeps: { noDiscovery: true, include: [] }, server: { middlewareMode: true, ws: false } })
  try {
    const { createCanvasReferenceResolver } = await server.ssrLoadModule('/src/features/canvas/model/reference-resolver.ts')
    const { buildCanvasRunNodePayload } = await server.ssrLoadModule('/src/features/canvas/model/workflow-payload.ts')
    const source = { id: 'module', type: 'video', config: { output_mode: 'element_replacement' }, inputs: {}, outputs: { video_url: draft().video.url } }
    const result = JSON.parse(JSON.stringify({ ...buildReplacementGeneration(draft(), models), id: 'result', type: 'video', outputs: {}, inputPorts: ['reference_images', 'video_url'], outputPorts: ['video_url'], x: 580, y: 0, status: 'idle' }))
    result.data.elementReplacementOwner = source.id
    const edges = [{ id: 'edge', source: 'module', target: 'result', sourceOutput: 'video_url', targetInput: 'video_url' }]
    const resolver = createCanvasReferenceResolver({ getNodes: () => [source, result], getEdges: () => edges, setEdges() {}, getArkAssets: () => [], collectUpstreamImageReferences: () => [], collectUpstreamImageUrls: () => [], extractNodeOutput: (node, key) => node.outputs[key], resolveMentionAssets: () => ({ images: [], videos: [] }), getNodeVideoPoster: () => '', propagateDataToNode() {}, getModelModes: () => seedance.capabilities.modes, getModelMaxReferenceImages: () => 30 })
    const refs = resolver.buildVideoReferencePayload(result)
    assert.equal(refs.reference_images.length, 30)
    assert.deepEqual(refs.reference_images, draft().images.map(image => image.url))
    assert.ok(refs.reference_image_roles.every(item => item.role === 'reference_image'))
    assert.equal(resolver.getVideoEffectiveMode(result), 'video_edit')
    source.outputs.video_url = 'https://example.com/next-edit.mp4'
    assert.deepEqual(resolver.getEffectiveVideoInputUrls(result), [draft().video.url])
    // The Canvas model controls clear duration when Seedance follows the source.
    result.config.duration = null
    result.config.frame_rate = 24
    result.inputs.frame_rate = 24
    const payload = buildCanvasRunNodePayload(result, { title: 'test', zoom: 1, panX: 0, panY: 0, nodes: [source, result], edges, getVideoEffectiveMode: resolver.getVideoEffectiveMode, buildVideoReferencePayload: resolver.buildVideoReferencePayload, buildNodeExecutionInputs: node => ({ ...node.inputs, ...resolver.buildVideoReferencePayload(node), video_urls: resolver.getEffectiveVideoInputUrls(node) }) })
    assert.equal(payload.nodes[1].duration, undefined)
    for (const fields of [payload.nodes[1], payload.nodes[1].config, payload.nodes[1].inputs]) assert.equal(fields.frame_rate, undefined)
    assert.equal(payload.edges[0].target_input, 'replacement_source')
    assert.equal(payload.nodes[1].reference_images, undefined)
    assert.equal(payload.nodes[1].inputs.reference_images.length, 30)
    assert.deepEqual(payload.nodes[1].inputs.video_urls, [draft().video.url])
    assert.throws(() => buildCanvasRunNodePayload(result, {
      nodes: [source, result], edges, getVideoEffectiveMode: resolver.getVideoEffectiveMode,
      buildVideoReferencePayload: resolver.buildVideoReferencePayload,
      buildNodeExecutionInputs: () => ({ video_urls: [draft().video.url], reference_images: [] })
    }), /替换素材与生成快照不一致/)
  } finally { await server.close() }
})

test('four kettle views describe a single product throughout a 19-second Seedance edit', () => {
  const model = { ...seedance, capabilities: { ...seedance.capabilities, resolutions: ['480p'] } }
  const d = { ...draft(), resolution: '480p', images: draft().images.slice(0, 4),
    video: { ...draft().video, width: 720, height: 1280, duration: 18.6 },
    prompt: '将视频中的电热水壶换成图片1、图片2、图片3和图片4中的电热水壶，保留背景、人物动作和运镜' }
  const legacy = buildReplacementGeneration(d, [model])
  assert.match(legacy.inputs.prompt, /连同外形一起替换/)
  assert.doesNotMatch(legacy.inputs.prompt, /逐段展示/)
  const auto = buildReplacementGeneration({ ...d, sameProduct: true }, [model])
  assert.match(auto.inputs.prompt, /能看清整件商品轮廓的实拍照/)
  const product = { ...d, sameProduct: true, productOverviewUrl: d.images[2].url }
  const spec = buildReplacementGeneration(product, [model])
  assert.ok(spec.inputs.prompt.startsWith('用户编辑要求：\n' + d.prompt))
  assert.match(spec.inputs.prompt, /图片3是商品全貌图/)
  assert.match(spec.inputs.prompt, /同一件商品的补充视角/)
  assert.doesNotMatch(spec.inputs.prompt, /逐段展示|换装/)
  assert.equal(spec.config.generation_mode, 'video_edit')
  assert.equal(spec.config.duration, 19)
  assert.deepEqual(spec.inputs.reference_images, d.images.map(image => image.url))
  assert.deepEqual(spec.inputs.video_urls, [d.video.url])
  assert.deepEqual(buildReplacementGeneration(JSON.parse(JSON.stringify(spec.data.elementReplacementSource)), [model]), spec)
  assert.match(replacementExample(product), /图片3中的实物/)
})

test('overview follows its image through removals and only applies to product replacement', () => {
  const d = { ...draft(), images: draft().images.slice(0, 3), prompt: '复刻商品演示动作', sameProduct: true, productOverviewUrl: draft().images[2].url }
  const renumbered = { ...d, ...removeReplacementImage(d, 0) }
  assert.match(buildReplacementGeneration(renumbered, models).inputs.prompt, /图片2是商品全貌图/)
  const single = { ...renumbered, ...removeReplacementImage(renumbered, 1) }
  const prompt = buildReplacementGeneration(single, models).inputs.prompt
  assert.match(prompt, /图片1是商品全貌图/)
  assert.doesNotMatch(prompt, /其余图片/)
  assert.doesNotMatch(buildReplacementGeneration({ ...d, mode: 'motion' }, models).inputs.prompt, /商品全貌图/)
})

test('picker follows the video+image catalog, prefers the active H3 route and preserves stored choices', () => {
  const editor = { ...seedance, code: 'happyhorse-1-0-video-edit', capabilities: { ...seedance.capabilities, modes: ['video_edit'], durations: null, max_reference_videos: 1 } }
  const routedH3 = { ...minimax, code: 'rayix-minimax-h3' }
  const eligible = [editor, seedance, routedH3]
  const catalog = [...eligible,
    { ...seedance, is_hidden: true },
    { ...seedance, model_type: 'image' },
    { ...seedance, code: 'video-subtitle-erase' },
    { ...seedance, capabilities: { ...seedance.capabilities, modes: ['image_to_video'] } },
    { ...seedance, capabilities: { ...seedance.capabilities, max_reference_videos: 0 } },
    { ...seedance, capabilities: { ...seedance.capabilities, max_reference_images: 0 } }]
  assert.deepEqual(replacementModels(catalog), eligible)
  assert.equal(defaultReplacementModel(eligible), routedH3)
  assert.equal(defaultReplacementModel([...eligible, minimax]), minimax)
  assert.equal(defaultReplacementModel([editor]), editor)
  assert.equal(defaultReplacementModel([]), undefined)
  const fresh = replacementDraft({ config: {} })
  assert.equal(fresh.model, minimax.code)
  assert.equal(fresh.resolution, '768p')
  assert.deepEqual(replacementDraft({ config: { elementReplacement: draft() } }), draft())
  assert.deepEqual(replacementModelSettings(editor, '768p'), { model: editor.code, resolution: '720p' })
  assert.equal(buildReplacementGeneration({ ...draft(), model: editor.code }, eligible).config.generation_mode, 'video_edit')
})

test('additional Canvas routes keep the selected model and respect video-specific reference limits', () => {
  const kling = { ...seedance, code: 'kling-v3-omni' }
  const d = { ...draft(), model: kling.code, images: draft().images.slice(0, 4), prompt: '使用图片4' }
  const spec = buildReplacementGeneration(d, [kling])
  assert.equal(spec.config.model, kling.code)
  assert.equal(spec.config.generation_mode, 'omni_reference')
  assert.deepEqual(spec.config.provider_options, { video_type: 'feature' })
  assert.equal(spec.config.generate_audio, false)
  assert.match(replacementError({ ...d, images: draft().images.slice(0, 5) }, [kling]), /4 张/)
  assert.match(replacementError({ ...d, video: { ...d.video, duration: 11 } }, [kling]), /10 秒/)
  const sd = { ...seedance, code: 'jinchuan-seedance-2-5' }
  assert.equal(buildReplacementGeneration({ ...draft(), model: sd.code }, [sd]).config.generation_mode, 'omni_reference')
})

test('estimate is visible with an empty draft and recalculates source seconds, output seconds, resolution and image surcharge', () => {
  const h3 = { ...minimax, pricing_config: {
    currency: 'CNY', sale_rule: { mode: 'multiplier', multiplier: '1.5' },
    quote_rule: { strategy: 'video_duration', price_per_second: { '768p': '.5', '2k': '.8' },
      bill_input_duration: true, included_input_image_count: 5, additional_input_image_price: '.2' }
  } }
  const fresh = replacementDraft({ config: {} })
  assert.deepEqual(replacementEstimate(fresh, h3), { points: 750, seconds: 5, outputSeconds: 5, count: 1, sample: true })
  const filled = { ...fresh, video: { ...draft().video, duration: 7.2 }, images: draft().images.slice(0, 7) }
  assert.equal(replacementEstimate(filled, h3).points, 1125)
  assert.equal(replacementEstimate({ ...filled, resolution: '2k' }, h3).points, 1764)
  assert.equal(replacementEstimate({ ...filled, resolution: '480p' }, h3), null)
})


test('custom duration, resolution and ratio survive reload and determine prompt, cost and execution', () => {
  const model = { ...minimax, pricing_config: { currency: 'CNY', sale_rule: { mode: 'multiplier', multiplier: '1' },
    quote_rule: { strategy: 'video_duration', price_per_second: { '2k': 1 }, bill_input_duration: true } } }
  const d = { ...draft(), model: minimax.code, resolution: '2k', duration: 5, ratio: '1:1',
    images: draft().images.slice(0, 1), prompt: '换成图片1', video: { ...draft().video, duration: 7 } }
  const restored = replacementDraft({ config: { elementReplacement: JSON.parse(JSON.stringify(d)) } })
  const spec = buildReplacementGeneration(restored, [model])
  assert.deepEqual([spec.config.duration, spec.config.resolution, spec.config.ratio, spec.data.ratioOverride], [5, '2k', '1:1', '1:1'])
  assert.match(spec.inputs.prompt, /输出视频时长为 5 秒/)
  assert.doesNotMatch(spec.inputs.prompt, /保持原片时长/)
  assert.equal(replacementEstimate(restored, model).points, 1200)
  assert.equal(replacementEstimate({ ...restored, duration: 9 }, model).points, 1600)
  assert.match(replacementError({ ...d, duration: 16 }, [model]), /输出时长/)
  assert.match(replacementError({ ...d, ratio: '2:1' }, [model]), /画面比例/)
})

test('source-inherited edit, feature video and mixed-reference duration limits reflect the selected mode', () => {
  assert.deepEqual(replacementOutputOptions(draft(), seedance), { durations: [], ratios: [] })
  assert.ok(replacementOutputOptions({ ...draft(), mode: 'motion' }, seedance).durations.includes(10))
  assert.match(replacementError({ ...draft(), duration: 5 }, models), /输出时长/)
  const wan = { ...seedance, code: 'wan3-0-video', capabilities: { ...seedance.capabilities, min_input_video_duration_seconds: 1, max_input_video_duration_seconds: 15 } }
  const d = { ...draft(), model: wan.code, duration: 20, video: { ...draft().video, duration: 3 } }
  assert.equal(replacementError(d, [wan]), '')
  assert.match(replacementError({ ...d, duration: 28 }, [wan]), /输出时长/)
  assert.match(replacementError({ ...d, video: { ...d.video, duration: 16 } }, [wan]), /原片/)
  const kling = { ...seedance, code: 'kling-v3-omni' }
  assert.equal(Math.max(...replacementOutputOptions(draft(), kling).durations), 10)
})

test('empty description builds a usable 1:1 edit with ordered person and product references', () => {
  const d = { ...draft(), prompt: '   ', model: minimax.code, resolution: '768p', duration: 5,
    images: draft().images.slice(0, 2) }
  assert.equal(replacementError(d, models), '')
  const spec = buildReplacementGeneration(d, models)
  for (const fragment of ['人物肖像', '人物与商品参考同时出现时分别替换', '图片1＝<Picture 1>', '图片2＝<Picture 2>',
    '<Video 1>', '一比一复刻', '手臂轨迹', '口型节奏', '标签排版', '避免叠音', '没有口播时', '输出视频时长为 5 秒']) {
    assert.ok(spec.inputs.prompt.includes(fragment), fragment)
  }
  assert.doesNotMatch(spec.inputs.prompt, /@参考|由 Doubao|保持原片时长/)
  assert.deepEqual(spec.inputs.reference_images, d.images.map(image => image.url))
  const product = buildReplacementGeneration({ ...d, sameProduct: true, productOverviewUrl: d.images[1].url }, models)
  assert.match(product.inputs.prompt, /图片2是商品全貌图/)
  assert.match(replacementError({ ...d, mode: 'motion' }, models), /请描述要迁移的动作/)
})
