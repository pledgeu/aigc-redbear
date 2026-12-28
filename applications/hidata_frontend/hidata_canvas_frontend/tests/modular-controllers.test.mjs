import assert from 'node:assert/strict'
import test, { after } from 'node:test'
import { registerHooks } from 'node:module'

const hooks = registerHooks({ resolve(specifier, context, next) {
  if (context.parentURL?.includes('/image-tools/task-controller.ts') && specifier.endsWith('/api/canvas-api')) return { url: 'data:text/javascript,export const canvasApi = { checkPrompt: async () => ({ allowed: true }) }', shortCircuit: true }
  if (context.parentURL?.includes('/canvas-session.ts') && specifier.endsWith('/shared/api/auth')) {
    return { url: 'data:text/javascript,export const getCachedUser = () => null', shortCircuit: true }
  }
  if (context.parentURL?.includes('/hidata_canvas_frontend/src/') && specifier.startsWith('.') && !/\.[a-z]+$/.test(specifier)) {
    return next(`${specifier}.ts`, context)
  }
  return next(specifier, context)
} })
after(() => hooks.deregister())
const base = '../src/features/canvas/model/'
const { createCanvasViewportController } = await import(`${base}viewport-controller.ts`)
const { getCanvasFocusViewport, getCanvasAutoFitZoom } = await import(`${base}canvas-geometry.ts`)
const { createCanvasNodeOrganization } = await import(`${base}node-organization-controller.ts`)
const { createCanvasDoodleController } = await import(`${base}doodle-controller.ts`)
const { createImageTaskController } = await import(`${base}image-tools/task-controller.ts`)
const { createImageEditorController } = await import(`${base}image-tools/editor-controller.ts`)
const { isAiUpscaleNode, imageUpscaleCreditCost } = await import(`${base}image-tools/upscale.ts`)
const ref = value => ({ value })
const node = (id, type = 'image') => ({ id, type, name: id, x: 20, y: 30, inputs: {}, outputs: {}, config: {}, status: 'idle', data: {} })

test('upscale uses its dedicated price even when a legacy node displays Image2', () => {
  const derived = node('legacy-hd')
  derived.config.model = 'Image2'
  derived.data.imageFeatureType = 'image-upscale-ai'
  assert.equal(isAiUpscaleNode(derived), true)
  assert.equal(isAiUpscaleNode(node('ordinary-image')), false)
  assert.equal(imageUpscaleCreditCost({ point_value_cny: '0.01', usd_cny_rate: '7', target_margin_rate: '0.8', minimum_charge_points: 1 }), 14)
  assert.equal(imageUpscaleCreditCost({ point_value_cny: '0.02', usd_cny_rate: '7.2', minimum_charge_points: 1 }), 8)
})

function imageTasks(derived, overrides) {
  return createImageTaskController({ nodes: ref([derived]), selectedNodeId: ref(derived.id), activeNodePrompt: ref(''),
    isSessionActive: () => true, renderPromptEditor() {}, buildSaveWorkflowPayload: () => ({ workflow_id: 'test' }),
    withSubmission: operation => operation(), saveCanvasState() {}, scheduleRemoteSave() {},
    submitImageTool: async () => ({ task_id: 't1' }), resumePendingCanvasTasks() {},
    waitForCanvasRunNodeTask: async () => ({ status: 'succeeded' }), applyGeneratedResultToNode: async () => {},
    ...overrides })
}

test('image tools survive Vue proxy replacement during autosave without losing dispatch or delivery', async () => {
  const { ref: vueRef } = await import('../node_modules/vue/index.mjs')
  for (const reconcileBeforeStart of [false, true]) {
    const derived = node('upscale-proxy')
    const nodes = vueRef([derived])
    if (reconcileBeforeStart) nodes.value = [...nodes.value]
    let submitted = 0, applied = 0
    const controller = imageTasks(derived, { nodes,
      withSubmission: async operation => { nodes.value = [...nodes.value]; return operation() },
      submitImageTool: async () => { submitted++; return { task_id: 'upscale-task' } },
      applyGeneratedResultToNode: async live => { applied++; live.status = 'succeeded' }
    })
    const result = await controller.runSpecializedImageTool({ derived, tool: 'upscale', imageBlob: new Blob(['source']) })
    await controller.applySpecializedImageResult(derived, derived, result, 'hd', 'AI 高清')
    assert.equal(submitted, 1)
    assert.equal(applied, 1)
    assert.equal(nodes.value[0].taskId, 'upscale-task')
    assert.equal(nodes.value[0].data.generationStage, 'completed')
  }
})

test('uncertain image submission preserves the request key and resumes without resubmitting', async () => {
  const derived = node('image-edit')
  let submitted = 0, resumed = 0, requestKey = ''
  const controller = imageTasks(derived, {
    submitImageTool: async (form, key) => {
      submitted++; requestKey = key
      assert.equal(JSON.parse(form.get('workflow')).node_id, derived.id)
      throw Object.assign(new Error('gateway timeout'), { status: 504 })
    },
    resumePendingCanvasTasks: () => { resumed++ },
    waitForCanvasRunNodeTask: () => { throw new Error('Cannot poll an unknown task ID') }
  })
  await assert.rejects(controller.runSpecializedImageTool({ derived, tool: 'upscale', imageBlob: new Blob(['source']) }),
    error => error.imageToolPending === true)
  assert.equal(submitted, 1)
  assert.equal(resumed, 1)
  assert.equal(derived.data.generationRequestKey, requestKey)
  assert.equal(derived.data.generationStage, 'submission_unknown')
})

test('an image response after leaving the workflow cannot update the old node', async () => {
  const derived = node('old-workflow-node')
  let active = true, resolveSubmission, applied = 0
  const submitted = new Promise(resolve => { resolveSubmission = resolve })
  const controller = imageTasks(derived, { isSessionActive: () => active,
    submitImageTool: () => submitted, applyGeneratedResultToNode: async () => { applied++ } })
  const operation = controller.runSpecializedImageTool({ derived, tool: 'upscale', imageBlob: new Blob(['source']) })
  await new Promise(resolve => setImmediate(resolve))
  active = false
  resolveSubmission({ task_id: 'late-task' })
  await assert.rejects(operation, error => error.imageToolPending === true)
  assert.equal(derived.taskId, undefined)
  assert.equal(applied, 0)
})

test('closing the editor prevents a pending source-image response from reopening it', async () => {
  const source = node('source'); source.outputUrl = '/api/upload/content/1'
  const imageEditor = ref({ visible: false, nodeId: '', sourceUrl: '', sourceBlob: null, title: '', initialTool: 'move' })
  let resolveSource
  const pending = new Promise(resolve => { resolveSource = resolve })
  const controller = createImageEditorController({ nodes: ref([source]), imageEditor,
    imageFeatureBusyNodeId: ref(''), expandedPromptNodeId: ref(''), imageGridCutMenuNodeId: ref(''),
    closeImageFeatureMenu() {}, notify() {}, fetchImageSourceBlob: () => pending })
  controller.openImageEditor(source)
  controller.closeImageEditor()
  resolveSource(new Blob(['image']))
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(imageEditor.value.visible, false)
  assert.equal(imageEditor.value.sourceBlob, null)
})

test('wheel capture preserves native node-menu scrolling without closing or moving the canvas', t => {
  globalThis.document = { querySelector: () => ({ getBoundingClientRect: () => ({ width: 800, height: 600 }) }) }
  t.after(() => { delete globalThis.document })
  const zoom = ref(1), panX = ref(40), panY = ref(60)
  let closed = 0
  const controller = createCanvasViewportController({ nodes: ref([]), zoom, panX, panY,
    canvasViewportSize: ref({ width: 800, height: 600 }), minimapModel: ref({ minX: 0, minY: 0, width: 800, height: 600 }),
    isInsidePromptInput: () => false, closeContextMenu: () => { closed++ } })
  for (const ctrlKey of [false, true]) {
    let prevented = false
    controller.handleCanvasWheel({ target: { closest: selector => selector.includes('.tap-node-menu') ? {} : null },
      deltaX: 0, deltaY: 120, deltaMode: 0, clientX: 100, clientY: 100, ctrlKey, metaKey: false,
      preventDefault: () => { prevented = true } })
    assert.equal(prevented, ctrlKey, 'ordinary scrolling stays native; pinch does not zoom the browser')
    assert.equal(closed, 0)
    assert.deepEqual([zoom.value, panX.value, panY.value], [1, 40, 60])
  }
  controller.handleCanvasWheel({ target: { closest: () => null }, deltaX: 0, deltaY: 120, deltaMode: 0,
    ctrlKey: false, metaKey: false, shiftKey: false, preventDefault() {} })
  assert.equal(closed, 1, 'scrolling outside the menu still operates the canvas')
  assert.equal(panY.value, -60)
})

test('viewport zoom preserves the world coordinate under the pointer', t => {
  globalThis.document = { querySelector: () => ({ getBoundingClientRect: () => ({ width: 800, height: 600 }) }) }
  t.after(() => { delete globalThis.document })
  const zoom = ref(1), panX = ref(40), panY = ref(60)
  const controller = createCanvasViewportController({ nodes: ref([]), zoom, panX, panY,
    canvasViewportSize: ref({ width: 800, height: 600 }), minimapModel: ref({ minX: 0, minY: 0, width: 800, height: 600 }),
    isInsidePromptInput: () => false, closeContextMenu() {} })
  controller.applyCanvasZoom(2, 200, 150)
  assert.equal((200 - panX.value) / zoom.value, 160)
  assert.equal((150 - panY.value) / zoom.value, 90)
})

test('focused editors fit below the header and above the toolbar on desktop and narrow screens', () => {
  for (const [width, height] of [[1249, 671], [1440, 900], [1920, 1080], [390, 844], [844, 390]]) {
    for (const [editorWidth, editorHeight] of [[1240, 886], [1240, 1026], [980, 746], [1180, 856]]) {
      const bounds = { minX: -700, minY: 120, maxX: -700 + editorWidth, maxY: 120 + editorHeight }
      const view = getCanvasFocusViewport(width, height, bounds)
      assert.ok(view.zoom <= .68)
      assert.ok(bounds.minX * view.zoom + view.panX >= (width <= 640 ? 64 : 96) - .01)
      assert.ok(bounds.maxX * view.zoom + view.panX <= width - (width <= 640 ? 20 : 48) + .01)
      assert.ok(bounds.minY * view.zoom + view.panY >= (width <= 640 ? 128 : 104) - .01)
      assert.ok(bounds.maxY * view.zoom + view.panY <= height - (width <= 640 ? 82 : 100) + .01)
    }
  }
  assert.ok(getCanvasAutoFitZoom(800, 600, 6000, 4000) < .45, 'large canvases must not stop shrinking before they fit')
})

test('focusing a node measures its absolute composer and does not change node coordinates', t => {
  const image = { ...node('new-image'), x: 500, y: -100, config: { ratio: '16:9' } }
  const zoom = ref(.98), panX = ref(-200), panY = ref(70)
  const stage = { left: 10, top: 20, width: 1249, height: 671 }
  const composer = { minX: 225, minY: 314, maxX: 1465, maxY: 744 }
  globalThis.document = {
    querySelector: () => ({ getBoundingClientRect: () => stage }),
    querySelectorAll: () => [{ dataset: { nodeId: image.id }, querySelectorAll: () => [{ getBoundingClientRect: () => ({
      left: stage.left + panX.value + composer.minX * zoom.value,
      top: stage.top + panY.value + composer.minY * zoom.value,
      right: stage.left + panX.value + composer.maxX * zoom.value,
      bottom: stage.top + panY.value + composer.maxY * zoom.value,
      width: 1240 * zoom.value, height: 430 * zoom.value
    }) }] }]
  }
  t.after(() => { delete globalThis.document })
  const controller = createCanvasViewportController({ nodes: ref([image]), zoom, panX, panY,
    canvasViewportSize: ref({ width: 1249, height: 671 }), minimapModel: ref({ minX: 0, minY: 0, width: 1249, height: 671 }),
    isInsidePromptInput: () => false, closeContextMenu() {} })
  controller.centerCanvasOnNode(image.id)
  assert.ok(composer.maxY * zoom.value + panY.value <= 571.01)
  assert.ok(composer.minX * zoom.value + panX.value >= 96)
  assert.ok(zoom.value < .6)
  assert.equal(image.x, 500)
  assert.equal(image.y, -100)
  const firstView = [zoom.value, panX.value, panY.value]
  controller.fitCanvas()
  firstView.forEach((value, index) => assert.ok(Math.abs(value - [zoom.value, panX.value, panY.value][index]) < .0001))
})

test('duplicating selected nodes remaps internal edges and commits once without mutating originals', () => {
  const first = node('a'), second = node('b'), outside = node('c')
  const nodes = ref([first, second, outside])
  const edges = ref([{ id: 'ab', source: 'a', target: 'b' }, { id: 'bc', source: 'b', target: 'c' }])
  const selectedNodeIds = ref(['a', 'b'])
  let commits = 0
  const controller = createCanvasNodeOrganization({ nodes, edges, selectedNodeIds, selectedNodeId: ref('b'),
    activeNodePrompt: ref(''), reviewReadOnly: false, getGroupCount: () => 0,
    commitMutation: () => { commits++ }, centerCanvasOnNodes() {}, inform() {} })
  controller.duplicateSelectedNodes()
  assert.equal(commits, 1)
  assert.equal(nodes.value.length, 5)
  assert.equal(edges.value.length, 3)
  assert.deepEqual([edges.value[2].source, edges.value[2].target], selectedNodeIds.value)
  assert.equal(first.x, 20)
  nodes.value[3].data.uploadPending = true
  controller.duplicateSelectedNodes()
  assert.equal(commits, 1, 'pending local media must not be cloned')
})

test('doodle planning failure cleans up its transient node and retains the failed image for recovery', async t => {
  const nodes = ref([]), edges = ref([]), selectedNodeId = ref('')
  let calls = 0, uploadedUrl = ''
  t.after(() => { if (uploadedUrl) URL.revokeObjectURL(uploadedUrl) })
  const controller = createCanvasDoodleController({ nodes, edges, selectedNodeId, selectedNodeIds: ref([]),
    selectedEdgeId: ref(''), activeNodePrompt: ref(''), doodleBoardVisible: ref(true), reviewReadOnly: false,
    closeContextMenu() {}, closePromptMenus() {},
    createNode: (type, x, y, extra) => ({ ...node(`n${nodes.value.length}`, type), x, y, ...extra }),
    propagateDataToNode() {}, getNodeModelOptions: () => ['Doubao 2.1 Pro', 'Seedream5.0 Lite'],
    isNodeModelOptionDisabled: () => false,
    quickGenerate: async () => { calls++; throw new Error('planner unavailable') },
    userFacingGenerationError: String, persistedNodePrompt: n => n.inputs.prompt || '',
    withSubmission: operation => operation(), saveCanvasState() {}, scheduleRemoteSave() {}, commitHistory() {}, viewportCenterPoint: () => ({ x: 400, y: 300 }),
    getMediaOutputs: (_, url) => ({ image_url: url }), findFreeNodePosition: (x, y) => ({ x, y }),
    replaceLocalMediaWithUploaded: async source => { uploadedUrl = source.outputUrl },
    markCanvasUploadFailed() {}, notify() {}, centerCanvasOnNode() {} })
  controller.saveDoodleBoard({ blob: new Blob(['image']), width: 640, height: 480, createGeneration: true })
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(calls, 1)
  assert.equal(nodes.value.length, 2)
  assert.equal(edges.value.length, 1)
  const target = nodes.value.find(n => n.data.doodleReferenceSourceId)
  assert.equal(target.status, 'failed')
  assert.equal(target.error, 'planner unavailable')
  assert.equal(selectedNodeId.value, target.id)
})


test('arranging and grouping a selection preserves unrelated nodes and graph connections', () => {
  const first = node('selected-a'), second = { ...node('selected-b'), x: 400, y: 800 }
  const outside = { ...node('outside'), x: -600, y: -300 }
  const originalOutside = structuredClone(outside)
  const nodes = ref([first, second, outside])
  const edges = ref([{ id: 'ab', source: first.id, target: second.id }, { id: 'bc', source: second.id, target: outside.id }])
  const originalEdges = structuredClone(edges.value)
  let commits = 0, centered = 0
  const controller = createCanvasNodeOrganization({ nodes, edges,
    selectedNodeIds: ref([first.id, second.id]), selectedNodeId: ref(second.id), activeNodePrompt: ref(''),
    reviewReadOnly: false, getGroupCount: () => 0, commitMutation: () => { commits++ },
    centerCanvasOnNodes: () => { centered++ }, inform() {} })
  controller.arrangeSelectedNodes()
  assert.equal(first.x, 20)
  assert.equal(first.y, 30)
  assert.ok(second.x > first.x)
  assert.equal(second.y, first.y)
  assert.deepEqual(outside, originalOutside)
  assert.deepEqual(edges.value, originalEdges)
  assert.equal(centered, 0)
  controller.groupSelectedNodes()
  assert.ok(first.data.groupId)
  assert.equal(second.data.groupId, first.data.groupId)
  assert.deepEqual(outside, originalOutside)
  controller.ungroupSelectedNodes()
  assert.equal(first.data.groupId, undefined)
  assert.equal(second.data.groupId, undefined)
  assert.equal(commits, 3)
})
