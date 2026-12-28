import test from 'node:test'
import assert from 'node:assert/strict'
import { ref } from 'vue'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({ '/lib/image-processing-loader': 'data:text/javascript,export const loadImageProcessing = async () => ({canvasToBlob: async () => new Blob(["tile"], {type:"image/png"})})' })
test.after(() => hooks.deregister())
const { createImageGridCutController } = await import('../src/features/canvas/model/image-tools/grid-cut-controller.ts')

test('all nine visible tiles receive a durable recovery identity before waiting for slow uploads', async () => {
  Object.assign(globalThis, {
    document: { createElement: () => ({ getContext: () => ({ drawImage() {} }) }) },
    createImageBitmap: async () => ({ width: 900, height: 900, close() {} })
  })
  const nodes = ref<any[]>([])
  const registered: any[] = []
  const controller = createImageGridCutController({
    nodes, edges: ref([]), selectedNodeId: ref(''), selectedEdgeId: ref(''), activeNodePrompt: ref(''),
    imageGridCutMenuNodeId: ref(''), imageGridCutSelection: ref({rows: 3, columns: 3}),
    imageGridCutHover: ref({rows: 0, columns: 0}), imageGridCutBusyNodeId: ref(''),
    closeNodeMenus() {}, closeImageFeatureMenu() {}, closePromptMenus() {},
    replaceLocalMediaWithUploaded: (node, file) => {
      node.data.uploadRecoveryId = `recovery-${registered.length}`
      registered.push({node, file})
      return registered.length > 9 ? Promise.resolve() : new Promise(() => {}) // first uploads remain in flight
    },
    markCanvasUploadFailed() {}, notify: (message) => { throw new Error(message) },
    createNode: (type, x, y, extra) => ({type, x, y, ...extra}) as any,
    getPrimaryOutput: () => 'output', inferTargetInput: () => 'image',
    saveCanvasState: () => true, scheduleRemoteSave() {},
    fetchImageSourceBlob: async () => new Blob(['source']),
    getMediaOutputs: (_type, src) => ({image_url: src})
  })
  await controller.splitImageNodeToGrid({id:'source',type:'image',name:'Image',x:0,y:0,config:{},data:{},outputUrl:'/api/upload/content/1'} as any)
  assert.equal(nodes.value.length, 9)
  assert.equal(registered.length, 9, 'queued tiles must be registered/backed up before any upload finishes')
  assert.ok(nodes.value.every(n => n.data.uploadRecoveryId))
  const lost = nodes.value[8]
  const originalId = lost.id
  URL.revokeObjectURL(lost.outputUrl)
  lost.status = 'failed'
  lost.outputUrl = ''
  lost.outputs = {}
  lost.data.src = ''
  assert.equal(controller.canRestoreGridCutTile(lost), true)
  await controller.restoreGridCutTile(lost)
  assert.equal(registered.length, 10)
  assert.equal(lost.id, originalId, 'recovery preserves the existing node identity')
  assert.equal(nodes.value.length, 9, 'recovery never adds duplicate tiles')
  assert.equal(lost.status, 'uploading')
  assert.ok(lost.data.uploadRecoveryId)
  assert.equal(controller.canRestoreGridCutTile(lost), false)
  for (const node of nodes.value) URL.revokeObjectURL(node.outputUrl)
})
