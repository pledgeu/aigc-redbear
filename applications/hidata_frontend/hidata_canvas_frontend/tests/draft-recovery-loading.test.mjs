import test from 'node:test'
import assert from 'node:assert/strict'
import { pathToFileURL } from 'node:url'
const { listPendingCanvasDrafts } = await import(process.env.CANVAS_DRAFT_RECOVERY ? pathToFileURL(process.env.CANVAS_DRAFT_RECOVERY).href : '../src/features/canvas/model/draft-recovery.ts')
const fixture = () => {
 const values = new Map(Array.from({length:60},(_,i)=>[`draft.workflow.${i}`,JSON.stringify({workflowId:String(i),userId:18,remoteCreated:false,nodes:[{id:'node',data:{prompt:'x'.repeat(4000)}}],savedAt:i,title:`Draft ${i}`})]))
 let reads=0
 return {values,get reads(){return reads},get length(){return values.size},key:i=>[...values.keys()][i]??null,getItem:key=>{reads++;return values.get(key)??null},setItem:(key,value)=>values.set(key,value)}
}
test('large account recovery discovery yields before reading bodies and between small batches', async () => {
 const storage=fixture(), batches=[]
 let previous=0
 const drafts=await listPendingCanvasDrafts(storage,'draft.workflow.',18,'59',{yieldToMain:async()=>{batches.push(storage.reads-previous);previous=storage.reads}})
 batches.push(storage.reads-previous)
 assert.equal(batches[0],0,'first paint must precede parsing unrelated project bodies')
 assert.ok(Math.max(...batches)<=4,JSON.stringify(batches))
 assert.equal(drafts.length,59)
 assert.equal(drafts[0].id,'58')
})
test('cancelled discovery stops without deleting recovery copies', async () => {
 const storage=fixture();let cancelled=false
 const result=await listPendingCanvasDrafts(storage,'draft.workflow.',18,'',{yieldToMain:async()=>{cancelled=true},isCancelled:()=>cancelled})
 assert.deepEqual(result,[])
 assert.equal(storage.reads,0)
 assert.equal(storage.length,60)
})
test('legacy records, journals, ownership and malformed records remain safe', async () => {
 const storage=fixture();storage.values.clear()
 const draft={workflowId:'a',userId:18,remoteCreated:false,nodes:[{id:'n'}],savedAt:1,title:'old'}
 storage.setItem('draft.workflow.a',JSON.stringify(draft))
 storage.setItem('draft.workflow.a.pending.tab',JSON.stringify({...draft,savedAt:2,title:'new'}))
 storage.setItem('draft.workflow.b',JSON.stringify({...draft,userId:19,workflowId:'b'}))
 storage.setItem('draft.workflow.c','broken')
 storage.setItem('draft.workflow.d',JSON.stringify({...draft,remoteCreated:true,workflowId:'d'}))
 const drafts=await listPendingCanvasDrafts(storage,'draft.workflow.',18,'',{yieldToMain:async()=>{}})
 assert.deepEqual(drafts,[{id:'a',title:'new',savedAt:2}])
 assert.equal(storage.length,5)
})
