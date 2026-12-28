import assert from 'node:assert/strict'
import test from 'node:test'
import { registerSourceHooks } from './support/sourceHooks.ts'
const state = globalThis as any
state.__rejectApi = {}
const js = (s: string) => `data:text/javascript,${encodeURIComponent(s)}`
const hooks = registerSourceHooks({ '/api/canvas-api': js('export const canvasApi=globalThis.__rejectApi'), '/shared/api/auth': js('export const hasAuthSession=()=>true') })
const { createCanvasGenerationController } = await import('../src/features/canvas/model/generation-controller.ts')
test.after(() => hooks.deregister())
for (const [status, quoteFailure] of [[400, false], [404, false], [422, false], [503, false], [503, true]] as const) test(`HTTP ${status} ${quoteFailure ? 'quote failure' : 'confirmed rejection'} stops and never resumes`, async () => {
  state.window = {setTimeout,clearTimeout,addEventListener(){},removeEventListener(){}}
  state.document = {addEventListener(){},removeEventListener(){},visibilityState:'visible'}
  const node: any = {id:'video',type:'video',status:'idle',inputs:{prompt:'apple tree'},config:{model:'token6688-seedance-2-5-promo'},data:{},outputs:{}}
  let posts=0, reads=0
  const noop=()=>{}
  state.__rejectApi.checkPrompt=async()=>({})
  state.__rejectApi.runNode=async()=>{posts++;throw Object.assign(new Error('当前算力紧张，请稍后重试。'),{status,payload:{success:false,data:{submission_rejected:true}}})}
  state.__rejectApi.getRunNodeSubmission=async()=>{reads++;throw new Error('unexpected recovery')}
  const controller=createCanvasGenerationController({getNodes:()=>[node],getSelectedNode:()=>node,getSelectedNodeId:()=>'',selectNode:noop,
    getActivePrompt:()=>'',setActivePrompt:noop,readEditorPrompt:()=>node.inputs.prompt,readPersistedPrompt:()=>node.inputs.prompt,
    propagateDataToNode:noop,isCompositeResult:()=>false,applyAutomaticModel:noop,ensureCompatibleModel:noop,modelAvailabilityError:()=>'',shouldCreateResultNode:()=>false,
    quoteCreditCost:quoteFailure ? async()=>{throw Object.assign(new Error('报价暂时不可用'),{status:503})} : undefined,
    getCreditCost:()=>1,getCredit:()=>1000,loadWallet:async()=>{},insufficientCreditMessage:()=>'',virtualHumanConfigError:()=>'',videoEditConfigError:()=>'',
    prepareReferenceUploads:async()=>{},buildRunNodePayload:()=>({}),withSubmission:async(submit:any)=>submit(),prioritizeSubmission:noop,
    flushAutoSave:async()=>{},saveLocalState:noop,scheduleRemoteSave:noop,setWorkflowId:noop,updateCachedPoint:noop,userFacingError:()=> '当前算力紧张，请稍后重试。',notify:noop,goToLogin:noop} as any)
  try { await controller.quickGenerate('video'); await controller.resumePendingCanvasTasks();
    assert.equal(node.status,'failed');assert.equal(node.data.generationStage,'submission_rejected');assert.equal(node.data.generationRequestKey,undefined);assert.equal(posts,quoteFailure ? 0 : 1);assert.equal(reads,0)
  } finally {controller.disposeGenerationController();delete state.window;delete state.document}
})
