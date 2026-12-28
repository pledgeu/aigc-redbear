import assert from 'node:assert/strict'
import test from 'node:test'
import { nextTick, reactive, ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'

// Regression coverage for the controllers extracted from pages/canvas/canvas.ts.
// Only the auth/network boundary is replaced; controller logic runs as shipped.
type Fetch = (url: string, init?: RequestInit) => Promise<Response>
const testState = globalThis as typeof globalThis & {
  __canvasTestUser: { id: number; account: string } | null
  __canvasTestFetch: Fetch
}
testState.__canvasTestUser = null
testState.__canvasTestFetch = async (url) => { throw new Error(`unexpected request ${url}`) }
const authStub = `data:text/javascript,${encodeURIComponent(`
  export const getCachedUser = () => globalThis.__canvasTestUser;
  export const hasAuthSession = () => Boolean(globalThis.__canvasTestUser);
  export const authFetch = (url, init) => globalThis.__canvasTestFetch(url, init);
`)}`
const hooks = registerSourceHooks({ '/shared/api/auth': authStub })
test.after(() => hooks.deregister())

class MemoryStorage {
  private items = new Map<string, string>()
  get length() { return this.items.size }
  key(index: number) { return [...this.items.keys()][index] ?? null }
  getItem(key: string) { return this.items.get(key) ?? null }
  setItem(key: string, value: string) { this.items.set(key, String(value)) }
  removeItem(key: string) { this.items.delete(key) }
  clear() { this.items.clear() }
}
Object.assign(globalThis, { localStorage: new MemoryStorage(), window: globalThis })

const modelRoot = '../src/features/canvas/model/'
const { createCanvasNodeModelCompatibility } = await import(`${modelRoot}node-model-compatibility.ts`)
const { createCanvasPortraitAssets } = await import(`${modelRoot}portrait-asset-controller.ts`)
const { createImageMultiGridController, MULTI_CAMERA_SKILL_ID } = await import(`${modelRoot}image-multi-grid.ts`)
const { createCanvasVideoEditorController } = await import(`${modelRoot}video-editor-controller.ts`)
const { createCanvasRouteState } = await import(`${modelRoot}canvas-route-state.ts`)
const { createCanvasToolSearch } = await import(`${modelRoot}canvas-tool-search.ts`)

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status })

const canvasNode = (overrides: Record<string, any> = {}): any => ({
  id: 'node', type: 'image', name: '节点', x: 0, y: 0, status: 'idle',
  inputs: {}, outputs: {}, config: {}, data: {}, ...overrides
})

const createRouter = (query: Record<string, unknown> = {}) => {
  const route = reactive({ path: '/canvas', params: {} as Record<string, string>, query: { ...query } as Record<string, any> })
  const replaced: any[] = []
  const router = {
    replace: async (location: any) => {
      replaced.push(location)
      route.query = { ...location.query }
    }
  }
  return { route, router, replaced }
}

// --- node search / toolbar -------------------------------------------------

const createSearch = (nodes: any[]) => {
  const state = {
    nodes: ref(nodes),
    activeTool: ref<any>('select'),
    canvasToolQuery: ref(''),
    canvasToolSearchScope: ref<any>('all'),
    canvasToolTypeFilter: ref<any>('all'),
    canvasToolActiveIndex: ref(0),
    canvasToolSearchRef: ref<any>({ focused: 0, focus() { this.focused++ } }),
    selectedNodeId: ref(''),
    selectedNodeIds: ref<string[]>([]),
    selectedEdgeId: ref('edge'),
    activeNodePrompt: ref(''),
    centered: [] as string[]
  }
  const search = createCanvasToolSearch({ ...state, centerCanvasOnNode: (id: string) => state.centered.push(id) })
  return { state, search }
}

test('node search filters by scope, type and hidden nodes and caps results', () => {
  const nodes = [
    canvasNode({ id: 'a', name: 'Hero shot', inputs: { prompt: 'sunset beach' } }),
    canvasNode({ id: 'b', type: 'video', name: 'Beach video', inputs: { prompt: 'waves' } }),
    canvasNode({ id: 'c', name: 'Hidden beach', data: { hiddenFromCanvas: true } }),
    ...Array.from({ length: 25 }, (_, index) => canvasNode({ id: `bulk-${index}`, name: `bulk ${index}` }))
  ]
  const { state, search } = createSearch(nodes)
  assert.equal(search.canvasToolSearchResults.value.length, 20, 'unfiltered search is capped at 20')

  state.canvasToolQuery.value = 'BEACH'
  assert.deepEqual(search.canvasToolSearchResults.value.map((node: any) => node.id), ['a', 'b'])
  state.canvasToolSearchScope.value = 'name'
  assert.deepEqual(search.canvasToolSearchResults.value.map((node: any) => node.id), ['b'])
  state.canvasToolSearchScope.value = 'prompt'
  assert.deepEqual(search.canvasToolSearchResults.value.map((node: any) => node.id), ['a'])
  state.canvasToolSearchScope.value = 'all'
  state.canvasToolTypeFilter.value = 'video'
  assert.deepEqual(search.canvasToolSearchResults.value.map((node: any) => node.id), ['b'])
})

test('search keyboard navigation wraps, focuses the chosen node and closes the panel', async () => {
  const nodes = [
    canvasNode({ id: 'a', name: 'first', inputs: { prompt: 'p-a' } }),
    canvasNode({ id: 'b', name: 'second', inputs: { prompt: 'p-b' } })
  ]
  const { state, search } = createSearch(nodes)
  await search.setTool('search')
  assert.equal(state.activeTool.value, 'search')
  assert.equal(state.canvasToolSearchRef.value.focused, 1, 'search input receives focus')

  const key = (name: string) => {
    let prevented = false
    search.handleCanvasSearchKeydown({ key: name, preventDefault: () => { prevented = true } } as any)
    return prevented
  }
  assert.ok(key('ArrowUp'))
  assert.equal(state.canvasToolActiveIndex.value, 1, 'ArrowUp wraps to the last result')
  key('ArrowDown')
  assert.equal(state.canvasToolActiveIndex.value, 0, 'ArrowDown wraps to the first result')
  key('ArrowDown')
  key('Enter')
  assert.equal(state.selectedNodeId.value, 'b')
  assert.deepEqual(state.selectedNodeIds.value, ['b'])
  assert.equal(state.selectedEdgeId.value, '')
  assert.equal(state.activeNodePrompt.value, 'p-b')
  assert.deepEqual(state.centered, ['b'])
  assert.equal(state.activeTool.value, 'select')

  await search.setTool('search')
  key('Escape')
  assert.equal(state.activeTool.value, 'select')
  await search.setTool('pan')
  await search.setTool('pan')
  assert.equal(state.activeTool.value, 'select', 'selecting the active tool toggles back to select')
  assert.equal(search.canvasSearchNodeSummary(canvasNode({ inputs: { prompt: 'x'.repeat(100) } })).length, 72)
})

// --- model dropdown ----------------------------------------------------------

const catalogModel = (code: string, model_type: string, capabilities: Record<string, unknown> = {}): any => ({
  id: 1, code, name: code, model_type, input_types: [], output_types: [],
  default_params: {}, pricing_config: {}, capabilities
})

const createCompatibility = (options: {
  models?: any[]; loaded?: boolean; loading?: boolean; promptReferences?: number;
  videoReferences?: string[]; videoInputs?: string[]; mode?: string; modelOptions?: string[]
} = {}) => {
  const calls: string[] = []
  const compatibility = createCanvasNodeModelCompatibility({
    enabledModels: ref(options.models || []),
    modelCatalogLoaded: ref(options.loaded ?? true),
    modelCatalogLoading: ref(options.loading ?? false),
    getNodeModelOptions: () => options.modelOptions || [],
    getModelDisplayName: (value: string) => value,
    getPromptReferenceItems: () => Array.from({ length: options.promptReferences || 0 }, (_, index) => ({ url: `r${index}` })),
    getVideoReferenceItems: () => (options.videoReferences || []).map((url) => ({ url })),
    getEffectiveVideoInputUrls: () => options.videoInputs || [],
    getVideoEffectiveMode: () => options.mode || '',
    videoModeForReferenceCount: (count: number) => (count > 1 ? 'r2v' : 'i2v'),
    ensureCompatibleVideoReferenceMode: () => { calls.push('video-mode') },
    isAssetReferenceUrl: (url: string) => url.startsWith('asset://'),
    ensureCompatibleNodeRatio: () => { calls.push('ratio') },
    ensureCompatibleNodeDuration: () => { calls.push('duration') },
    ensureCompatibleNodeResolution: () => { calls.push('resolution') },
    normalizeReferences: (value: unknown) => (Array.isArray(value) ? value : value ? [value] : []).map(String),
    resolvePromptMentionAssets: () => ({ audios: [], videos: [] })
  } as any)
  return { compatibility, calls }
}

test('SD2.5 with saved video references stays selected and is rejected without silently switching models', () => {
  const node = canvasNode({ type: 'video', config: { model: 'SD2.5' }, inputs: { video_urls: ['saved-video'] } })
  const { compatibility, calls } = createCompatibility({
    models: [catalogModel('jinchuan-seedance-2-5', 'video', { max_reference_videos: 0 })],
    videoInputs: ['saved-video'], modelOptions: ['Seedance2.0']
  })
  compatibility.ensureCompatibleNodeModel(node)
  assert.equal(node.config.model, 'SD2.5')
  assert.deepEqual(node.inputs.video_urls, ['saved-video'])
  assert.deepEqual(calls, [])
  assert.equal(compatibility.isNodeSelectedModelDisabled(node), true)
  assert.equal(compatibility.getNodeSelectedModelDisplayName(node), 'SD2.5')
  assert.match(compatibility.getNodeModelDisabledReason(node, 'SD2.5'), /暂不支持视频参考/)
})

test('model dropdown disables options until the catalog is loaded and the model exists', () => {
  const node = canvasNode({ config: { model: 'catalog-only-image' } })
  const loading = createCompatibility({ loading: true }).compatibility
  assert.equal(loading.isNodeModelOptionDisabled(node, 'catalog-only-image'), true)
  assert.equal(loading.getNodeModelDisabledReason(node, 'x'), '正在同步可用模型')
  assert.equal(loading.getNodeSelectedModelDisplayName(node), '正在加载模型…')
  const refreshing = createCompatibility({ loading: true, models: [catalogModel('catalog-only-image', 'image')] }).compatibility
  assert.equal(refreshing.isNodeModelOptionDisabled(node, 'catalog-only-image'), true, 'known models stay disabled while the catalog refreshes')

  const unloaded = createCompatibility({ loaded: false }).compatibility
  assert.equal(unloaded.getNodeModelDisabledReason(node, 'x'), '请先同步可用模型')
  assert.equal(unloaded.getNodeSelectedModelDisplayName(node), 'catalog-only-image')

  const ready = createCompatibility({ models: [catalogModel('catalog-only-image', 'image')] }).compatibility
  assert.equal(ready.isNodeModelOptionDisabled(node, 'catalog-only-image'), false)
  assert.equal(ready.isNodeSelectedModelDisabled(node), false)
  assert.equal(ready.getNodeSelectedModelDisplayName(node), 'catalog-only-image')
  assert.equal(ready.isNodeModelOptionDisabled(node, 'missing-model'), true)
  assert.equal(ready.getNodeModelDisabledReason(node, 'missing-model'), '当前模型不可用，请手动选择其他模型')
})

test('image models whose catalog reference limit is exceeded are not offered', () => {
  const models = [
    catalogModel('one-ref-image', 'image', { max_reference_images: 1, modes: ['text_to_image', 'image_edit'] }),
    catalogModel('many-ref-image', 'image', { max_reference_images: 8, modes: ['text_to_image', 'image_edit'] }),
    catalogModel('text-only-image', 'image', { modes: ['text_to_image'] })
  ]
  const node = canvasNode()
  const withTwo = createCompatibility({ models, promptReferences: 2 }).compatibility.getCompatibleImageModels(node)
  assert.ok(!withTwo.includes('one-ref-image'))
  assert.ok(withTwo.includes('many-ref-image'))
  assert.ok(!withTwo.includes('text-only-image'), 'reference input requires an image_edit capable model')

  const withNone = createCompatibility({ models, promptReferences: 0 }).compatibility.getCompatibleImageModels(node)
  assert.ok(withNone.includes('one-ref-image'))
  assert.ok(withNone.includes('text-only-image'))
})

test('image routing requires the authorized mode and preserves unavailable saved selections', () => {
  const text = catalogModel('nano-banana-3-text-to-image', 'image', { modes: ['text_to_image'] })
  const edit = catalogModel('nano-banana-3-image-edit', 'image', { modes: ['image_edit'], max_reference_images: 2 })
  const check = (models: any[], count: number) => {
    const node = canvasNode({ type: 'image', config: { model: 'Nano Banana 3' } })
    const { compatibility } = createCompatibility({ models, promptReferences: count, modelOptions: ['Nano Banana 3'] })
    compatibility.ensureCompatibleNodeModel(node)
    return {
      model: node.config.model,
      disabled: compatibility.isNodeSelectedModelDisabled(node),
      reason: compatibility.getNodeModelDisabledReason(node, 'Nano Banana 3')
    }
  }
  assert.equal(check([text], 1).disabled, true)
  assert.match(check([text], 1).reason, /参考图/)
  assert.equal(check([text], 1).model, 'Nano Banana 3')
  assert.equal(check([edit], 0).disabled, true)
  assert.equal(check([text, { ...edit, is_hidden: true }], 1).disabled, true)
  assert.equal(check([text, edit], 3).disabled, true)
  assert.equal(check([text, edit], 2).model, edit.code)
  assert.equal(check([text, edit], 2).disabled, false)
  assert.equal(check([edit, text], 0).model, text.code)
  assert.equal(check([edit, text], 0).disabled, false)
})

test('HappyHorse cannot borrow a sibling route that does not accept the current media', () => {
  const node = canvasNode({ type: 'video', config: { model: 'HappyHorse 1.1' } })
  const models = [catalogModel('happyhorse-1-1-t2v', 'video')]
  const check = () => createCompatibility({ models, videoReferences: ['image'] }).compatibility.isNodeSelectedModelDisabled(node)
  assert.equal(check(), true)
  models.push(catalogModel('happyhorse-1-1-i2v', 'video'))
  assert.equal(check(), false)
})

test('HappyHorse runtime model follows references and video inputs', () => {
  const resolve = (options: Parameters<typeof createCompatibility>[0], config: Record<string, unknown> = {}) => (
    createCompatibility(options).compatibility.resolveNodeRuntimeModel(
      canvasNode({ type: 'video', config }), 'HappyHorse 1.1'
    )
  )
  assert.equal(resolve({}), 'HappyHorse 1.1 T2V')
  assert.equal(resolve({ videoReferences: ['https://a/1.png'] }), 'HappyHorse 1.1 I2V')
  assert.equal(resolve({ videoReferences: ['https://a/1.png', 'https://a/2.png'] }), 'HappyHorse 1.1 R2V')
  assert.equal(resolve({ videoReferences: ['asset://asset-1'] }), 'HappyHorse 1.1 R2V')
  assert.equal(resolve({ videoReferences: ['https://a/1.png'] }, { generation_mode: 'omni_reference' }), 'HappyHorse 1.1 R2V')
  assert.equal(resolve({ videoInputs: ['https://a/clip.mp4'] }), 'HappyHorse Video Edit')
  assert.equal(
    createCompatibility({}).compatibility.resolveNodeRuntimeModel(canvasNode({ type: 'text' }), 'any-model'),
    'any-model',
    'non-media nodes keep their selection'
  )
})

test('ensureCompatibleNodeModel keeps a valid choice and preserves unavailable model selections', () => {
  const kept = canvasNode({ config: { model: 'Nano Banana' } })
  const { compatibility, calls } = createCompatibility({ modelOptions: ['Image2', 'Nano Banana'] })
  compatibility.ensureCompatibleNodeModel(kept)
  assert.equal(kept.config.model, 'Nano Banana')
  assert.equal(kept.config.imageEditMode, 'generate')
  assert.deepEqual(calls, ['ratio', 'duration', 'resolution'])

  const fallback = canvasNode({ config: { model: 'Retired model' } })
  createCompatibility({ modelOptions: ['Nano Banana', 'Image2'], promptReferences: 1 })
    .compatibility.ensureCompatibleNodeModel(fallback)
  assert.equal(fallback.config.model, 'Retired model')
  assert.equal(fallback.config.imageEditMode, undefined)

  const firstOption = canvasNode({ config: { model: 'Retired model' } })
  createCompatibility({ modelOptions: ['Nano Banana'] }).compatibility.ensureCompatibleNodeModel(firstOption)
  assert.equal(firstOption.config.model, 'Retired model')

  const text = canvasNode({ type: 'text', config: { model: 'keep' } })
  const untouched = createCompatibility({ modelOptions: ['Image2'] })
  untouched.compatibility.ensureCompatibleNodeModel(text)
  assert.equal(text.config.model, 'keep')
  assert.deepEqual(untouched.calls, [])
})

// --- route state and draft isolation ----------------------------------------

test('route query helpers read first values and clear the new-canvas flag', async () => {
  const { route, router, replaced } = createRouter({ workflow: ['wf-1', 'wf-2'], node: 'n-1', new: '1', keep: 'x' })
  const state = createCanvasRouteState({ route: route as any, router: router as any, draftUserId: 1 })
  assert.equal(state.workflowQueryId(), 'wf-1')
  assert.equal(state.focusedNodeQueryId(), 'n-1')
  assert.equal(state.isNewCanvasRoute(), true)
  state.clearNewCanvasRouteFlag()
  await nextTick()
  assert.deepEqual(replaced, [{ path: '/canvas', query: { workflow: ['wf-1', 'wf-2'], node: 'n-1', keep: 'x' } }])
  assert.equal(state.isNewCanvasRoute(), false)
  state.clearNewCanvasRouteFlag()
  assert.equal(replaced.length, 1, 'no navigation when the flag is already absent')
  delete route.query.workflow
  route.params.canvasId = 'path-workflow'
  assert.equal(state.workflowQueryId(), 'path-workflow')
})

test('handoffs and drafts are only honoured for the account that wrote them', () => {
  localStorage.clear()
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const { route, router } = createRouter()
  const state = createCanvasRouteState({ route: route as any, router: router as any, draftUserId: 7 })

  localStorage.setItem('hidataai.canvas.home-handoff.v1', JSON.stringify({ userId: 7 }))
  assert.equal(state.hasHomeHandoff(), true)
  localStorage.setItem('hidataai.canvas.home-handoff.v1', JSON.stringify({ userId: 8 }))
  assert.equal(state.hasHomeHandoff(), false)
  assert.equal(localStorage.getItem('hidataai.canvas.home-handoff.v1'), null, 'foreign handoff is discarded')
  localStorage.setItem('hidataai.canvas.home-handoff.v1', '{broken')
  assert.equal(state.hasHomeHandoff(), false)
  assert.equal(localStorage.getItem('hidataai.canvas.home-handoff.v1'), null, 'malformed handoff is discarded')

  const ownKey = 'hidataai.canvas.draft.v1.7.workflow.wf-9'
  localStorage.setItem(ownKey, JSON.stringify({ userId: 7, workflowId: 'wf-9', nodes: [{ id: 'n' }] }))
  assert.equal(state.hasPersistedCanvasWorkflow('wf-9'), true)
  assert.equal(state.hasPersistedCanvasWorkflow(''), false)
  localStorage.setItem(ownKey, JSON.stringify({ userId: 8, workflowId: 'wf-9', nodes: [] }))
  assert.equal(state.hasPersistedCanvasWorkflow('wf-9'), false, "another user's draft is ignored")

  localStorage.setItem('hidataai.canvas.draft.v1.7.workflow.new', JSON.stringify({ userId: 7, nodes: [] }))
  assert.equal(state.hasPersistedCanvasDraft(), false, 'an empty new-canvas draft is not restorable')
  localStorage.setItem('hidataai.canvas.draft.v1.7.workflow.new', JSON.stringify({ userId: 7, nodes: [{ id: 'n' }] }))
  assert.equal(state.hasPersistedCanvasDraft(), true)

  testState.__canvasTestUser = null
  assert.equal(state.hasPersistedCanvasDraft(), false, 'signed-out sessions have no draft key')
})

test('legacy drafts migrate only into the owning account and never overwrite', () => {
  localStorage.clear()
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const { route, router } = createRouter()
  const state = createCanvasRouteState({ route: route as any, router: router as any, draftUserId: 7 })
  const own = JSON.stringify({ userId: 7, workflowId: 'wf-a', nodes: [] })
  const foreign = JSON.stringify({ userId: 9, workflowId: 'wf-b', nodes: [] })
  localStorage.setItem('hidataai.canvas.draft.v1', foreign)
  localStorage.setItem('hidataai.canvas.draft.v1.7', own)
  localStorage.setItem('hidataai.canvas.draft.v1.7.workflow.wf-b', 'existing')
  state.migrateOwnedLegacyCanvasDraft()
  assert.equal(localStorage.getItem('hidataai.canvas.draft.v1.7.workflow.wf-a'), own)
  assert.equal(localStorage.getItem('hidataai.canvas.draft.v1.7.workflow.wf-b'), 'existing')
  assert.equal(localStorage.getItem('hidataai.canvas.draft.v1'), null)
  assert.equal(localStorage.getItem('hidataai.canvas.draft.v1.7'), null)
  testState.__canvasTestUser = null
})

// --- timeline editor ---------------------------------------------------------

const createVideoEditor = (nodes: any[], query: Record<string, unknown> = {}, options: { readOnly?: boolean; hydrating?: boolean } = {}) => {
  const { route, router, replaced } = createRouter(query)
  const state = {
    nodes: ref(nodes),
    selectedNodeId: ref(''),
    selectedNodeIds: ref<string[]>([]),
    selectedEdgeId: ref('edge'),
    canvasHydrating: ref(Boolean(options.hydrating)),
    informed: [] as string[],
    events: [] as string[],
    saves: 0,
    remoteSaves: 0
  }
  const editor = createCanvasVideoEditorController({
    route: route as any,
    router: router as any,
    reviewReadOnly: Boolean(options.readOnly),
    ...state,
    isVideoMergeCandidate: (node: any) => node.type === 'video' && Boolean(node.outputUrl),
    inform: (message: string) => state.informed.push(message),
    closeContextMenu: () => state.events.push('close-context'),
    closePromptMenus: () => state.events.push('close-prompt'),
    viewportCenterPoint: () => ({ x: 500, y: 300 }),
    createNode: (type: any, x: number, y: number, extra: any) => canvasNode({ type, x, y, ...extra }),
    saveCanvasState: () => { state.saves++ },
    scheduleRemoteSave: () => { state.remoteSaves++ }
  })
  return { editor, state, route, replaced }
}

test('timeline editor mode and initial source come from the route', () => {
  const video = canvasNode({ id: 'v1', type: 'video', outputUrl: 'https://cdn/v1.mp4' })
  const second = canvasNode({ id: 'v2', type: 'video', outputUrl: 'https://cdn/v2.mp4' })
  const music = canvasNode({ id: 'm1', type: 'music', outputUrl: 'https://cdn/m1.mp3', data: { mediaDuration: 12 } })
  const empty = canvasNode({ id: 'v3', type: 'video' })

  const active = createVideoEditor([empty, video, second, music], { mode: 'editor', timeline: 'project', source: 'v2' })
  assert.equal(active.editor.isVideoEditorMode.value, true)
  assert.equal(active.editor.videoEditorResolvedInitialNodeId.value, 'v2')
  assert.deepEqual(active.editor.videoEditorAssets.value.map((asset: any) => [asset.nodeId, asset.kind]), [
    ['v1', 'video'], ['v2', 'video'], ['m1', 'audio']
  ])
  assert.equal(active.editor.videoEditorAssets.value[2].duration, 12)

  const fallback = createVideoEditor([empty, video, second], { mode: 'editor', timeline: 'project', source: 'v3' })
  fallback.state.selectedNodeId.value = 'v2'
  assert.equal(fallback.editor.videoEditorResolvedInitialNodeId.value, 'v2', 'selected playable video is preferred')
  fallback.state.selectedNodeId.value = ''
  assert.equal(fallback.editor.videoEditorResolvedInitialNodeId.value, 'v1', 'first playable video otherwise')

  const hydrating = createVideoEditor([], { mode: 'editor', timeline: 'project', source: 'v9' }, { hydrating: true })
  assert.equal(hydrating.editor.videoEditorResolvedInitialNodeId.value, 'v9', 'requested id survives hydration')

  assert.equal(createVideoEditor([], { mode: 'editor' }).editor.isVideoEditorMode.value, false)
  assert.equal(
    createVideoEditor([], { mode: 'editor', timeline: 'project' }, { readOnly: true }).editor.isVideoEditorMode.value,
    false,
    'read-only review never enters the editor'
  )
})

test('timeline editor entry, exit and export keep canvas state consistent', async () => {
  const video = canvasNode({ id: 'v1', type: 'video', outputUrl: 'https://cdn/v1.mp4' })
  const { editor, state, route, replaced } = createVideoEditor([video], { workflow: 'wf' })

  await editor.openVideoEditor(canvasNode({ id: 'v0', type: 'video' }))
  assert.deepEqual(state.informed, ['请先为视频节点添加可用素材'])
  assert.equal(replaced.length, 0)

  state.selectedNodeId.value = 'v1'
  editor.openVideoEditorFromToolbar()
  await nextTick()
  assert.deepEqual(route.query, { workflow: 'wf', mode: 'editor', timeline: 'project', source: 'v1' })
  assert.deepEqual(state.events, ['close-context', 'close-prompt'])
  assert.equal(state.saves, 1, 'canvas is saved locally before entering the editor')

  await editor.closeVideoEditor()
  assert.deepEqual(route.query, { workflow: 'wf' })

  editor.handleVideoEditorExported({})
  assert.equal(state.nodes.value.length, 1, 'export without a video URL is ignored')
  editor.handleVideoEditorExported({ video_url: 'https://cdn/cut.mp4', task_id: 't1', duration: 9, timeline: { ratio: '9:16', fps: 25 } })
  const created = state.nodes.value[1]
  assert.equal(created.x, 400)
  assert.equal(created.y, 200)
  assert.equal(created.outputUrl, 'https://cdn/cut.mp4')
  assert.deepEqual(created.config, { ratio: '9:16', frame_rate: 25, generation_mode: 'timeline_edit', duration: 9 })
  assert.equal(created.status, 'succeeded')
  assert.equal(state.selectedNodeId.value, created.id)
  assert.deepEqual(state.selectedNodeIds.value, [created.id])
  assert.equal(state.selectedEdgeId.value, '')
  assert.equal(state.saves, 2)
  assert.equal(state.remoteSaves, 1)
})

// --- multi-grid image features ----------------------------------------------

const createMultiGrid = (overrides: Record<string, any> = {}) => {
  const state = {
    imageMultiGridFeature: ref<any>(''),
    imageMultiGridSettings: ref({
      characterRatio: '1:1', characterPromptTemplate: '', multiCameraMode: 'stable', multiCameraCustomPrompt: '',
      storyboardPrompt: '', storyboardPromptTemplate: '', superStoryboardPrompt: '',
      superStoryboardPromptTemplate: '', superStoryboardResolution: '4k'
    }),
    imageFeatureBusyNodeId: ref(''),
    selectedNodeId: ref(''),
    activeNodePrompt: ref(''),
    promptCaretOffset: ref(0),
    enabledModels: ref([]),
    canvasSkillMap: new Map([
      ['storyboard-nine-grid', { id: 'storyboard-nine-grid', label: '九宫格分镜', icon: '', description: '', prompt: '' }],
      [MULTI_CAMERA_SKILL_ID, {
        id: MULTI_CAMERA_SKILL_ID, label: '多机位', icon: '', description: '', prompt: '',
        parameters: [{ id: 'variation', label: '', defaultValue: 'stable', options: [] }]
      }]
    ]),
    saves: 0,
    remoteSaves: 0,
    renders: 0,
    generated: [] as string[],
    prepared: [] as any[]
  }
  const controller = createImageMultiGridController({
    ...state,
    promptSkillIds: (prompt: string) => (prompt.includes('#multi') ? [MULTI_CAMERA_SKILL_ID] : []),
    persistedNodePrompt: (node: any) => String(node.inputs.prompt || ''),
    parsePromptMentions: (prompt: string) => ({ cleanPrompt: prompt.replace('#multi', '') }),
    renderPromptEditor: () => { state.renders++ },
    ensureCanvasSkillsForAction: async () => true,
    prepareImageSkillFeature: (source: any, skillId: string, name: string, options: any) => {
      const derived = canvasNode({ id: `${source.id}-${skillId}`, name, config: { ...options } })
      state.prepared.push({ skillId, options })
      return derived
    },
    quickGenerate: async (nodeId: string) => { state.generated.push(nodeId) },
    saveCanvasState: () => { state.saves++ },
    scheduleRemoteSave: () => { state.remoteSaves++ },
    ...overrides
  } as any)
  return { controller, state }
}

test('multi-grid features gate execution on required prompts and expose layout metadata', () => {
  const { controller, state } = createMultiGrid()
  assert.equal(controller.canRunImageMultiGrid.value, false)
  assert.equal(controller.imageMultiGridPreviewCellCount.value, 0)

  const expected: Record<string, [number, string]> = {
    'character-three-view': [5, '2k'],
    'multi-camera-nine-grid': [9, '2k'],
    'storyboard-nine-grid': [9, '2k'],
    'super-storyboard': [8, '4k']
  }
  for (const [feature, [cells, resolution]] of Object.entries(expected)) {
    controller.selectImageMultiGridFeature(feature)
    assert.equal(controller.imageMultiGridCurrentFeature.value?.id, feature)
    assert.equal(controller.imageMultiGridPreviewCellCount.value, cells)
    assert.equal(controller.imageMultiGridResolution.value, resolution)
  }

  controller.selectImageMultiGridFeature('storyboard-nine-grid')
  assert.equal(controller.canRunImageMultiGrid.value, false, 'storyboard needs a story prompt')
  state.imageMultiGridSettings.value.storyboardPrompt = '  主角出发 '
  assert.equal(controller.canRunImageMultiGrid.value, true)

  controller.selectImageMultiGridFeature('multi-camera-nine-grid')
  assert.equal(controller.canRunImageMultiGrid.value, true, 'stable multi-camera needs no prompt')
  controller.setImageMultiGridSetting('multiCameraMode', 'custom')
  assert.equal(controller.canRunImageMultiGrid.value, false, 'custom multi-camera needs a prompt')
  state.imageMultiGridSettings.value.multiCameraCustomPrompt = '俯拍'
  assert.equal(controller.canRunImageMultiGrid.value, true)
  assert.equal(controller.getImageMultiGridPreviewPosition(1), '50% 50%')
  assert.equal(controller.getImageMultiGridPreviewPosition(42), '50% 50%')
})

test('multi-camera skill switches to a text model only when visible text is requested', () => {
  const { controller } = createMultiGrid()
  const node = (prompt: string, extra: Record<string, any> = {}) => canvasNode({ inputs: { prompt }, config: { resolution: '1k' }, ...extra })

  const portrait = node('#multi 人物站在海边，不要文字')
  controller.applyAutomaticMultiCameraModel(portrait)
  assert.equal(portrait.config.model, 'Nano Banana 2 edit')
  assert.equal(portrait.config.resolution, '2k')
  assert.equal(portrait.config.imageEditMode, 'edit')
  assert.equal(portrait.data.skillModelReason, 'portrait-consistency')

  const poster = node('#multi 海报需要清晰的标题文字')
  controller.applyAutomaticMultiCameraModel(poster)
  assert.equal(poster.config.model, 'Image2 edit')
  assert.equal(poster.data.skillModelReason, 'text-fidelity')

  const manual = node('#multi 标题文字', { data: { skillModelManual: true } })
  controller.applyAutomaticMultiCameraModel(manual)
  assert.equal(manual.config.model, undefined, 'manual model choice is respected')

  const withoutSkill = node('标题文字')
  controller.applyAutomaticMultiCameraModel(withoutSkill)
  assert.equal(withoutSkill.config.model, undefined)
  assert.equal(controller.hasMultiCameraSkill(node('#multi')), true)
})

test('running a multi-grid feature prepares, prompts and generates a derived node', async () => {
  const { controller, state } = createMultiGrid()
  controller.selectImageMultiGridFeature('storyboard-nine-grid')
  state.imageMultiGridSettings.value.storyboardPrompt = '  主角出发 '
  await controller.runImageMultiGridFeature(canvasNode({ id: 'src' }))

  assert.deepEqual(state.prepared, [{ skillId: 'storyboard-nine-grid', options: { model: 'Image2 edit', resolution: '2k' } }])
  assert.deepEqual(state.generated, ['src-storyboard-nine-grid'])
  assert.equal(state.activeNodePrompt.value, '@{技能:storyboard-nine-grid|九宫格分镜}\n主角出发')
  assert.equal(state.promptCaretOffset.value, state.activeNodePrompt.value.length)
  assert.equal(state.saves, 1)
  assert.equal(state.remoteSaves, 1)
  assert.equal(state.renders, 1)
  assert.equal(state.imageFeatureBusyNodeId.value, '')

  await controller.runImageMultiGridFeature(canvasNode({ id: 'uploading', status: 'uploading' }))
  assert.equal(state.generated.length, 1, 'uploading sources are ignored')
})

test('multi-camera run applies skill defaults and busy state is released after failures', async () => {
  const failing = createMultiGrid({ quickGenerate: async () => { throw new Error('quota') } })
  failing.controller.selectImageMultiGridFeature(MULTI_CAMERA_SKILL_ID)
  await assert.rejects(failing.controller.runImageMultiGridFeature(canvasNode({ id: 'src' })), /quota/)
  assert.equal(failing.state.imageFeatureBusyNodeId.value, '', 'busy flag is cleared in finally')

  let derived: any
  const ok = createMultiGrid({
    prepareImageSkillFeature: (source: any, skillId: string) => (derived = canvasNode({ id: `${source.id}-${skillId}` }))
  })
  ok.controller.selectImageMultiGridFeature(MULTI_CAMERA_SKILL_ID)
  await ok.controller.runImageMultiGridFeature(canvasNode({ id: 'src' }))
  assert.deepEqual(derived.config.skillParameters[MULTI_CAMERA_SKILL_ID], { variation: 'stable', contentPriority: 'portrait' })

  const skipped = createMultiGrid({ ensureCanvasSkillsForAction: async () => false })
  skipped.controller.selectImageMultiGridFeature(MULTI_CAMERA_SKILL_ID)
  await skipped.controller.runImageMultiGridFeature(canvasNode({ id: 'src' }))
  assert.deepEqual(skipped.state.generated, [], 'nothing runs when skills are unavailable')
  assert.equal(skipped.state.imageFeatureBusyNodeId.value, '')
})

// --- portrait assets --------------------------------------------------------

const portraitAsset = (id: string, overrides: Record<string, any> = {}) => ({
  id, assetUri: `asset://${id}`, groupId: '', name: id, kind: 'virtual', status: 'Active',
  source: 'volcengine', providerCode: 'volcengine', createdAt: '', updatedAt: '', removable: false, ...overrides
})

const createPortraits = (nodes: any[], assets: any[] = []) => {
  const state = {
    nodes: ref(nodes),
    arkVirtualHumanAssets: ref<any[]>(assets),
    arkPortraitAssetState: ref({
      loading: false, configured: false, projectName: '', region: '', manualCount: 0, remoteCount: 0,
      warning: '', providerWarnings: {}
    }),
    arkPortraitUploadState: ref({ uploading: false, error: '', status: '', providerCode: 'volcengine' as const, targetNodeId: '' }),
    arkPortraitFileInputRef: ref<any>({ value: 'stale', clicks: 0, click() { this.clicks++ } }),
    portraitLibrary: ref({ visible: false, targetNodeId: '', query: '', source: 'all' as const }),
    portraitUploadPickingTargetId: ref(''),
    referencePickingTargetId: ref('picking'),
    notices: [] as string[],
    removedMentions: [] as string[],
    saves: 0,
    remoteSaves: 0
  }
  const controller = createCanvasPortraitAssets({
    ...state,
    enabledModels: ref([]),
    getArkPortraitMode: (node: any) => node.config.ark_portrait_mode || 'virtual',
    getPortraitProviderCode: () => 'volcengine',
    buildVideoReferencePayload: (node: any) => ({
      generation_mode: 'omni_reference', reference_images: [...(node.config.ids || [])], reference_image_roles: []
    }),
    setSelectedArkPortraitAssetIds: (node: any, ids: string[]) => { node.config.ids = ids },
    getConfiguredArkPortraitAssetIds: (node: any) => node.config.ids || [],
    getVideoReferenceItems: (node: any) => (node.config.ids || []).map((id: string) => ({ url: id })),
    supportsRealPortraitMode: () => true,
    getArkVirtualHumanAsset: (id: string) => state.arkVirtualHumanAssets.value.find((asset) => asset.id === id),
    isArkPortraitAssetSelected: (node: any, id: string) => (node.config.ids || []).includes(id),
    removeImageMentionFromPrompt: (_node: any, mention: string) => { state.removedMentions.push(mention) },
    saveCanvasState: () => { state.saves++ },
    scheduleRemoteSave: () => { state.remoteSaves++ },
    notify: (message: string) => { state.notices.push(message) }
  } as any)
  return { controller, state }
}

test('portrait lists start empty and only use assets supplied for the current session', async () => {
  const { controller, state } = createPortraits([], [portraitAsset('asset-previous')])
  testState.__canvasTestUser = null
  await controller.loadArkPortraitAssets()
  assert.deepEqual(state.arkVirtualHumanAssets.value, [])
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  testState.__canvasTestFetch = async () => json({ code: 200, data: { items: [] } })
  await controller.loadArkPortraitAssets()
  assert.deepEqual(state.arkVirtualHumanAssets.value, [])
})

test('portrait upload validates files before any request is made', async () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const requests: string[] = []
  testState.__canvasTestFetch = async (url) => { requests.push(url); return json({}) }
  const video = canvasNode({ id: 'v1', type: 'video', config: {} })
  const { controller, state } = createPortraits([video])

  controller.openArkPortraitUpload(video)
  assert.equal(state.arkPortraitFileInputRef.value.clicks, 1)
  assert.equal(state.arkPortraitFileInputRef.value.value, '', 'stale file selection is cleared')
  assert.equal(state.arkPortraitUploadState.value.targetNodeId, 'v1')

  const upload = (file: File) => controller.uploadArkPortraitAsset({ target: { files: [file], value: 'x' } } as any)
  await upload(new File(['x'], 'portrait.txt', { type: 'text/plain' }))
  assert.equal(state.arkPortraitUploadState.value.error, '虚拟人像素材仅支持JPG、PNG、WebP或GIF图片')
  await upload(new File([new Uint8Array(20 * 1024 * 1024 + 1)], 'portrait.png', { type: 'image/png' }))
  assert.equal(state.arkPortraitUploadState.value.error, '人像图片不能超过 20MB')
  assert.deepEqual(requests, [])
  assert.equal(state.arkPortraitUploadState.value.uploading, false)
})

test('successful portrait upload is polled, merged and auto-selected on the target node', async () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const requests: string[] = []
  testState.__canvasTestFetch = async (url, init) => {
    requests.push(`${init?.method || 'GET'} ${url}`)
    const record = { id: 41, asset_id: 'asset-new', file_id: 17, group_id: 'group-p', display_name: 'me', provider_code: 'volcengine' }
    if (url === '/api/ark-portrait-assets/upload') {
      const form = init?.body as FormData
      assert.equal(form.get('display_name'), 'me')
      assert.equal(form.get('provider_code'), 'volcengine')
      assert.equal((form.get('file') as File).name, 'me.png')
      return json({ ...record, status: 'PROCESSING' }, 202)
    }
    if (url === '/api/ark-portrait-assets/41?provider_code=volcengine&refresh=true') {
      return json({ ...record, status: 'ACTIVE', source_url: '/api/upload/content/17' })
    }
    return json({ items: [], total: 0, limit: 100, offset: 0 })
  }
  const video = canvasNode({ id: 'v1', type: 'video', config: { ids: ['asset-old'] } })
  const { controller, state } = createPortraits([video])
  controller.openArkPortraitUpload(video)
  await controller.uploadArkPortraitAsset({ target: { files: [new File(['x'], 'me.png', { type: 'image/png' })], value: 'x' } } as any)

  assert.equal(state.arkPortraitUploadState.value.error, '')
  assert.equal(state.arkPortraitUploadState.value.status, '虚拟人像已创建并自动选中')
  assert.equal(state.arkPortraitUploadState.value.uploading, false)
  assert.deepEqual(video.config.ids, ['asset-old', 'asset-new'])
  assert.equal(video.config.ark_portrait_mode, 'virtual')
  assert.deepEqual(video.inputs.reference_images, ['asset-old', 'asset-new'])
  const active = state.arkVirtualHumanAssets.value[0]
  assert.equal(active.id, 'asset-new')
  assert.equal(active.recordId, 41)
  assert.equal(active.source, 'volcengine')
  assert.equal(active.previewUrl, '/api/upload/content/17')
  assert.equal(state.saves, 1)
  assert.equal(state.remoteSaves, 1)
  assert.equal(requests[0], 'POST /api/ark-portrait-assets/upload')
  assert.equal(requests[1], 'GET /api/ark-portrait-assets/41?provider_code=volcengine&refresh=true')
  assert.equal(requests.filter((request) => request.includes('ark-portrait-assets?provider_code=')).length, 4, 'all providers are re-synced')
})

test('portrait upload failure is reported and leaves selection untouched', async () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  testState.__canvasTestFetch = async () => json({ code: 500, message: '供应商不可用' }, 500)
  const video = canvasNode({ id: 'v1', type: 'video', config: { ids: [] } })
  const { controller, state } = createPortraits([video])
  controller.openArkPortraitUpload(video)
  await controller.uploadArkPortraitAsset({ target: { files: [new File(['x'], 'me.jpg', { type: 'image/jpeg' })], value: 'x' } } as any)
  assert.equal(state.arkPortraitUploadState.value.error, '供应商不可用')
  assert.equal(state.arkPortraitUploadState.value.status, '')
  assert.equal(state.arkPortraitUploadState.value.uploading, false)
  assert.deepEqual(video.config.ids, [])
  assert.equal(state.saves, 0)
})

test('portrait sync keeps working providers when one provider fails', async () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  testState.__canvasTestFetch = async (url) => {
    if (url.includes('provider_code=ecloud')) return json({ code: 500, message: '移动云超时' }, 500)
    if (url.includes('provider_code=rayix')) {
      return json({ code: 200, data: { configured: true, remote_count: 1, items: [{ id: 47, asset_id: 'ast-r1', status: 'ACTIVE', provider_code: 'rayix' }] } })
    }
    return json({ code: 200, data: { items: [], manual_count: 2 } })
  }
  const { controller, state } = createPortraits([])
  await controller.loadArkPortraitAssets(true)
  const sync = state.arkPortraitAssetState.value
  assert.equal(sync.loading, false)
  assert.equal(sync.configured, true)
  assert.equal(sync.remoteCount, 1)
  assert.equal(sync.manualCount, 0)
  assert.equal((sync.providerWarnings as any).ecloud, '移动云超时')
  assert.match(sync.warning, /移动云超时/)
  assert.ok(state.arkVirtualHumanAssets.value.some((asset) => asset.id === 'ast-r1' && asset.providerCode === 'rayix'))

  testState.__canvasTestFetch = async () => json({ code: 500, message: 'down' }, 500)
  await controller.loadArkPortraitAssets()
  assert.equal(state.arkPortraitAssetState.value.loading, false)
  assert.equal(state.arkPortraitAssetState.value.warning, 'down', 'total failure is surfaced without clearing assets')
  assert.ok(state.arkVirtualHumanAssets.value.length > 0)
})

test('admin and creator portrait lists use the same user-scoped provider pages and handle empty results', async () => {
  const requests: string[] = []
  testState.__canvasTestFetch = async url => {
    requests.push(url)
    const { pathname, searchParams } = new URL(url, 'https://local.test')
    assert.equal(pathname, '/api/ark-portrait-assets')
    assert.equal(searchParams.get('status'), 'ACTIVE')
    assert.equal(searchParams.get('limit'), '100')
    assert.equal(searchParams.has('refresh'), false)
    assert.equal(searchParams.has('user_id'), false)
    return json({ items: [], total: 0, offset: 0, limit: 100 })
  }
  for (const role of ['admin', 'user']) {
    testState.__canvasTestUser = { id: 7, account: role, role } as any
    const { controller, state } = createPortraits([])
    await controller.loadArkPortraitAssets()
    assert.equal(state.arkPortraitAssetState.value.warning, '')
    assert.deepEqual(state.arkVirtualHumanAssets.value, [])
    assert.match(controller.getArkPortraitAssetStatusText(canvasNode({ type: 'video' })), /已同步 0 个可用人像/)
  }
  assert.equal(requests.length, 8)
})

test('manual portrait sync paginates, refreshes pending records and drops unusable assets', async () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const requests: string[] = []
  testState.__canvasTestFetch = async url => {
    requests.push(url)
    const row = { id: 17, asset_id: 'asset-v', provider_code: 'volcengine', display_name: 'Cloud' }
    if (url === '/api/ark-portrait-assets/17?provider_code=volcengine&refresh=true') return json({ ...row, status: 'ACTIVE' })
    const { searchParams } = new URL(url, 'https://local.test')
    assert.equal(searchParams.has('refresh'), false)
    assert.equal(searchParams.has('status'), false)
    if (searchParams.get('provider_code') !== 'volcengine') return json({ items: [], total: 0 })
    if (searchParams.get('offset') === '0') return json({ items: [{ ...row, status: 'PROCESSING' }], total: 2 })
    return json({ items: [{ ...row, id: 18, asset_id: 'asset-failed', status: 'FAILED' }], total: 2 })
  }
  const { controller, state } = createPortraits([])
  await controller.loadArkPortraitAssets(true)
  assert.equal(state.arkPortraitAssetState.value.warning, '')
  assert.deepEqual(state.arkVirtualHumanAssets.value.map(asset => asset.recordId), [17])
  assert.equal(requests.length, 6)
})

test('portrait removal uses the owner record ID and clears the selected reference only on success', async () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const requests: string[] = []
  let forbidden = true
  testState.__canvasTestFetch = async (url, init) => {
    if (init?.method === 'DELETE') {
      requests.push(url)
      if (forbidden) return json({ code: 404, message: '人像素材不存在' }, 404)
      return json({ code: 200, success: true, data: { id: 108, deleted: true } })
    }
    return json({ items: [], total: 0 })
  }
  const video = canvasNode({ id: 'v1', type: 'video', config: { ids: ['asset-cloud'] } })
  const item = portraitAsset('asset-cloud', { recordId: 108, removable: true })
  const { controller, state } = createPortraits([video], [item])
  const previous = window.confirm
  window.confirm = () => true
  try {
    await controller.deleteArkPortraitAsset(video, item)
    assert.deepEqual(video.config.ids, ['asset-cloud'])
    assert.equal(state.saves, 0)
    forbidden = false
    await controller.deleteArkPortraitAsset(video, item)
    assert.deepEqual(requests, ['/api/ark-portrait-assets/108', '/api/ark-portrait-assets/108'])
    assert.deepEqual(video.config.ids, [])
    assert.equal(state.saves, 1)
    assert.deepEqual(state.arkVirtualHumanAssets.value, [])
  } finally {
    window.confirm = previous
  }
})

test('portrait library filters, orders selected assets first and toggles selection', () => {
  testState.__canvasTestUser = { id: 7, account: 'owner' }
  const video = canvasNode({ id: 'v1', type: 'video', config: { ids: ['asset-b'] } })
  const assets = [
    portraitAsset('asset-a', { name: 'Alice', updatedAt: '2026-01-02' }),
    portraitAsset('asset-b', { name: 'Bob', updatedAt: '2026-01-01' }),
    portraitAsset('asset-c', { name: 'Carol', source: 'manual', updatedAt: '2026-01-03' }),
    portraitAsset('asset-real', { name: 'Real', kind: 'real' })
  ]
  const { controller, state } = createPortraits([video], assets)

  controller.openArkPortraitLibrary(video)
  assert.equal(state.portraitLibrary.value.visible, true)
  assert.deepEqual(controller.filteredPortraitLibraryAssets.value.map((asset: any) => asset.id), ['asset-b', 'asset-c', 'asset-a'])
  state.portraitLibrary.value.source = 'manual'
  assert.deepEqual(controller.filteredPortraitLibraryAssets.value.map((asset: any) => asset.id), ['asset-c'])
  state.portraitLibrary.value.source = 'cloud'
  state.portraitLibrary.value.query = 'ali'
  assert.deepEqual(controller.filteredPortraitLibraryAssets.value.map((asset: any) => asset.id), ['asset-a'])
  assert.equal(controller.getArkPortraitAssetSourceLabel(assets[2]), '本地登记')

  controller.selectArkPortraitAsset(video, assets[0])
  assert.deepEqual(video.config.ids, ['asset-b', 'asset-a'])
  controller.selectArkPortraitAsset(video, assets[1])
  assert.deepEqual(video.config.ids, ['asset-a'])
  assert.deepEqual(state.removedMentions, ['portrait-asset:asset-b'])
  assert.equal(state.saves, 2)

  controller.closeArkPortraitLibrary()
  assert.equal(state.portraitLibrary.value.visible, false)
  assert.deepEqual(controller.filteredPortraitLibraryAssets.value, [])
})

test('portrait reference limit blocks uploads and explains why', () => {
  const video = canvasNode({ id: 'v1', type: 'video', config: { ids: Array.from({ length: 9 }, (_, index) => `asset-${index}`) } })
  const { controller, state } = createPortraits([video])
  controller.openArkPortraitUpload(video)
  assert.equal(state.arkPortraitFileInputRef.value.clicks, 0)
  assert.deepEqual(state.notices, ['当前模型最多支持 9 张参考图，请先移除一张后再添加人像'])
})
