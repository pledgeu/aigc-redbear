import assert from 'node:assert/strict'
import test from 'node:test'
import { reactive } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'

const state = globalThis as any
state.__singleImageApi = {}
const js = (source: string) => `data:text/javascript,${encodeURIComponent(source)}`
const hooks = registerSourceHooks({
  '/api/canvas-api': js('export const canvasApi = globalThis.__singleImageApi'),
  '/shared/api/auth': js('export const hasAuthSession = () => true')
})
const { createCanvasGenerationController } = await import('../src/features/canvas/model/generation-controller.ts')
const { createCanvasGenerationResults } = await import('../src/features/canvas/model/generation-result-controller.ts')
const { isCanvasGeneratedImageNode } = await import('../src/features/canvas/model/media-versions.ts')
test.after(() => hooks.deregister())

for (const kind of ['upload', 'empty', 'generated'] as const) {
for (const format of ['png', 'gif'] as const) {
for (const delivery of ['immediate', 'polled', 'lost-response'] as const) {
  test(`Image2.6 ${format} ${kind} ${delivery}: one delivery destination`, async () => {
    state.window = { setTimeout, clearTimeout, addEventListener() {}, removeEventListener() {} }
    state.document = { addEventListener() {}, removeEventListener() {}, visibilityState: 'visible' }
    const source: any = { id: 'upload', type: 'image', name: '商品原图', x: 0, y: 0,
      status: 'succeeded', inputs: { prompt: 'change background' },
      outputUrl: '/api/upload/content/1', outputs: { image_url: '/api/upload/content/1' },
      config: { model: 'Image2.6', output_format: format },
      data: { src: '/api/upload/content/1', fileName: 'original.png', mime: 'image/png',
        manualReferenceAssets: [{ id: 'reference', url: '/reference.png' }] } }
    if (kind === 'empty') { source.outputUrl = ''; source.outputs = {}; source.data = {} }
    if (kind === 'generated') { source.taskId = 'previous-task'; source.data.generatedInPlace = true }
    let nodes = reactive([source])
    const edges: any[] = []
    let ids = 0, submits = 0, submittedNodeId = ''
    const noop = () => {}
    const results = createCanvasGenerationResults({
      createId: prefix => `${prefix}-${++ids}`,
      graph: { sizeOf: () => ({ width: 300, height: 300 }),
        createNode: (type, x, y, extra) => ({ type, x, y, ...extra } as any),
        appendResult: (parent, child) => { nodes.push(child); edges.push({ source: parent.id, target: child.id }) },
        outgoingTargets: () => [], propagate: noop },
      editor: { isSelected: () => false, selectResult: noop, refresh: noop, setTextPrompt: noop },
      lockOutsideMask: noop, saveLocalState: noop
    })
    const delivered: any = { status: 'succeeded', task_id: 'GT-image26', output_url: '/api/upload/content/2',
      outputs: { task_id: 'GT-image26', images: [
        { image_url: '/api/upload/content/2', file_id: 2 },
        ...(format === 'gif' ? [{ image_url: '/api/upload/content/3', file_id: 3 }] : [])
      ] } }
    state.__singleImageApi.checkPrompt = async () => ({})
    state.__singleImageApi.runNode = async (payload: any) => {
      submits++; submittedNodeId = payload.node_id
      if (delivery === 'lost-response') throw Object.assign(new Error('connection lost'), { status: 503 })
      return delivery === 'immediate' ? delivered : { status: 'running', task_id: 'GT-image26' }
    }
    state.__singleImageApi.getRunNodeSubmission = async () => delivered
    state.__singleImageApi.getRunNodeTask = async () => {
      // Production delivers to the submitted node before the browser callback.
      await results.applyGeneratedResultToNode(nodes.find(node => node.id === submittedNodeId)!, delivered)
      return delivered
    }
    const controller = createCanvasGenerationController({
      getNodes: () => nodes, getSelectedNode: () => source, getSelectedNodeId: () => '',
      selectNode: noop, getActivePrompt: () => '', setActivePrompt: noop,
      readEditorPrompt: () => source.inputs.prompt, readPersistedPrompt: node => node.inputs.prompt,
      propagateDataToNode: noop, isCompositeResult: () => false,
      applyAutomaticModel: noop, ensureCompatibleModel: noop, modelAvailabilityError: () => '',
      shouldCreateResultNode: node => !isCanvasGeneratedImageNode(node) && Boolean(node.outputUrl),
      createPendingResultNode: (results as any).createPendingResultNode,
      getCreditCost: () => 1, getCredit: () => 1000, loadWallet: async () => {},
      insufficientCreditMessage: () => '', virtualHumanConfigError: () => '', videoEditConfigError: () => '',
      prepareReferenceUploads: async () => {}, buildRunNodePayload: node => ({ node_id: node.id }),
      withSubmission: async (submit, nodeId) => {
        // Autosave reconciles an array of live Vue proxies before dispatch.
        nodes = reactive(nodes.map(node => node))
        const result = await submit()
        if (delivery === 'immediate') await results.applyGeneratedResultToNode(nodes.find(node => node.id === nodeId)!, result)
        return result
      },
      prioritizeSubmission: noop, flushAutoSave: async () => {}, saveLocalState: noop,
      scheduleRemoteSave: noop, setWorkflowId: noop, updateCachedPoint: noop,
      createResultNode: results.createGeneratedResultNode, applyResultToNode: results.applyGeneratedResultToNode,
      userFacingError: String, notify: noop, goToLogin: noop
    })
    try {
      await controller.quickGenerate(source.id)
      if (delivery === 'lost-response') {
        const restored = JSON.parse(JSON.stringify(nodes))
        nodes.splice(0, nodes.length, ...restored)
        await controller.resumePendingCanvasTasks()
      }
      assert.equal(submits, 1)
      assert.equal(nodes.filter(node => node.outputUrl === delivered.output_url).length, 1,
        'one PNG task must not overwrite the upload and append the same image as another node')
      const expectedNodes = kind === 'upload' ? 2 : 1
      if (kind === 'upload') assert.equal(nodes.find(node => node.id === 'upload')!.outputUrl, '/api/upload/content/1')
      assert.equal(nodes.length, expectedNodes)
      const output = nodes.find(node => node.id === submittedNodeId)!
      assert.equal(output.id, submittedNodeId, 'the server and browser must deliver to the same persisted node')
      assert.equal(output.taskId, delivered.task_id)
      assert.deepEqual(output.data.manualReferenceAssets, source.data.manualReferenceAssets)
      assert.equal(output.data.imageGenerationVersions.filter((v: any) => v.taskId === delivered.task_id).length, format === 'gif' ? 2 : 1)
      assert.deepEqual(edges, kind === 'upload' ? [{ source: 'upload', target: output.id }] : [])
      await controller.resumePendingCanvasTasks()
      assert.equal(nodes.length, expectedNodes)
    } finally {
      controller.disposeGenerationController()
      delete state.window; delete state.document
    }
  })
}
}
}
