import assert from 'node:assert/strict'
import test from 'node:test'
import fs from 'node:fs'
import { registerSourceHooks } from './support/sourceHooks.ts'
const hooks = registerSourceHooks({'/shared/api/auth':'data:text/javascript,export const getCachedUser=()=>null;export const hasAuthSession=()=>false;export const authFetch=()=>{throw new Error("Unexpected network")}'})
test.after(() => hooks.deregister())
const { createCanvasReferenceResolver } = await import('../src/features/canvas/model/reference-resolver.ts')
const models = JSON.parse(fs.readFileSync(new URL('./fixtures/token6688-video.json', import.meta.url), 'utf8'))
function resolver(model: any, count: number) {
 const node:any={id:'target',type:'video',config:{model:model.code,generation_mode:'omni_reference',generation_mode_manual:true},inputs:{},data:{}}
 const refs=Array.from({length:count},(_,i)=>({nodeId:`image-${i}`,url:`https://example.com/${i}.png`}))
 const controls=createCanvasReferenceResolver({getNodes:()=>[node],getEdges:()=>[],setEdges:()=>{},getArkAssets:()=>[],
  collectUpstreamImageReferences:()=>refs,collectUpstreamImageUrls:()=>refs.map(r=>r.url),extractNodeOutput:()=>'',
  resolveMentionAssets:()=>({images:[],videos:[]}),getNodeVideoPoster:()=>'',propagateDataToNode:()=>{},
  getModelModes:()=>model.capabilities.modes,getModelMaxReferenceImages:()=>model.capabilities.max_reference_images})
 return {node,refs,controls}
}
for (const model of models) test(`${model.code}: every selected reference reaches the payload without truncation`,()=>{
 const {node,refs,controls}=resolver(model,model.capabilities.max_reference_images+1)
 const payload=controls.buildVideoReferencePayload(node)
 assert.deepEqual(payload.reference_images,refs.map(r=>r.url))
 assert.equal(payload.reference_image_roles.length,refs.length)
 assert.ok(payload.reference_image_roles.every(r=>r.role==='reference_image'))
})
