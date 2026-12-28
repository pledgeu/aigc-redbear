// Actual canvas controls, with the existing production API contract at the network seam.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.CANVAS_TEST_URL || 'http://127.0.0.1:5345'
const api = process.env.CANVAS_TEST_LEGACY === '1' ? '/api/canvas/workflows' : '/api/canvas'
;(async () => {
 const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_EXECUTABLE})
 try {
  const context = await browser.newContext({viewport:{width:1440,height:950}})
  await context.addInitScript(()=>localStorage.setItem('user',JSON.stringify({id:1,username:'single-image-test',point:10000})))
  let doc={id:'21',revision:1,save_epoch:'0',save_tokens:{},title:'Image2.6 one output',nodes:[{
   id:'upload',type:'image',name:'商品原图',x:80,y:100,status:'succeeded',inputs:{prompt:'A red cube'},
   outputs:{image_url:'/api/upload/content/1',file_id:1},outputUrl:'/api/upload/content/1',
   config:{model:'Image2.6',output_format:'png',resolution:'2k',ratio:'1:1',imageEditMode:'generate'},
   data:{src:'/api/upload/content/1',fileId:1,fileName:'original.png',mime:'image/png',promptDraft:'A red cube',skillModelManual:true},inputPorts:[],outputPorts:[]
  }],edges:[],viewport:{x:100,y:80,zoom:0.6}}
  const runs=[],errors=[],paths=[]
  const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=','base64')
  const output={task_id:'GT-one',status:'succeeded',output_url:'/api/upload/content/2',outputs:{task_id:'GT-one',image_url:'/api/upload/content/2',images:[{file_id:2,image_url:'/api/upload/content/2'}]}}
  await context.route('**/*',async route=>{
   const q=route.request(),url=new URL(q.url()),p=url.pathname
   if(url.origin!==new URL(base).origin)return route.abort()
   if(!p.startsWith('/api/'))return route.continue()
   paths.push(`${q.method()} ${p}`)
   const ok=data=>route.fulfill({json:{code:200,success:true,data}})
   if(p.startsWith('/api/upload/content/'))return route.fulfill({contentType:'image/png',body:png})
   if(p==='/api/auth/me')return ok({id:1,username:'single-image-test',point:10000,user:{id:1,username:'single-image-test',point:10000},profile:{}})
   if(p==='/api/billing/points/overview')return route.fulfill({json:{balance:10000}})
   if(p===`${api}/21`)return ok(doc)
   if(p===api&&q.method()==='POST'){
    const sent=q.postDataJSON();if(process.env.CANVAS_TEST_LEGACY!=='1')assert.equal(sent.revision,doc.revision)
    if (process.env.CANVAS_TEST_LEGACY==='1' && sent.save_delta) {
     const merge=(kind)=>{const d=sent.save_delta;const byId=new Map(doc[kind].filter(n=>!d[`delete_${kind}`].includes(n.id)).map(n=>[n.id,n]));for(const n of sent[kind])if(d[`upsert_${kind}`].includes(n.id))byId.set(n.id,n);return [...byId.values()]}
     doc={...doc,nodes:merge('nodes'),edges:merge('edges'),revision:doc.revision+1}
    } else doc={...doc,...sent,revision:doc.revision+1}
    return ok(doc)
   }
   if(p===`${api}/run-node`){
    const sent=q.postDataJSON();runs.push(sent)
    assert.notEqual(sent.node_id,'upload','the task must target the derived node before dispatch')
    assert.ok(doc.nodes.some(n=>n.id===sent.node_id),'delivery target must already be persisted')
    assert.equal(doc.nodes.find(n=>n.id==='upload').outputUrl,'/api/upload/content/1')
    assert.ok(sent.edges.some(e=>e.source==='upload'&&e.target===sent.node_id))
    assert.ok(doc.edges.some(e=>e.source==='upload'&&e.target===sent.node_id),'source connection must be durable before dispatch')
    const target=sent.nodes.find(n=>n.id===sent.node_id)
    assert.equal(target.inputs.model,'gpt-image-2-6-image-edit','uploaded references must use the edit route')
    assert.equal(target.inputs.output_format,'png','unchecked GIF must remain PNG')
    assert.ok(JSON.stringify(target.inputs).includes('/api/upload/content/1'),'keep the original image reference')
    // Reproduce production durable delivery BEFORE its foreground callback.
    const saved=doc.nodes.find(n=>n.id===sent.node_id)
    Object.assign(saved,{taskId:'GT-one',status:'succeeded',outputUrl:output.output_url,outputs:output.outputs})
    saved.data={...saved.data,src:output.output_url,generatedInPlace:true}
    doc.revision++
    return ok({...output,workflow_id:'21',canvas_id:'21',revision:doc.revision})
   }
   if(p==='/api/ai/models')return route.fulfill({json:{items:[{
    id:1021,code:'gpt-image-2-6-text-to-image',name:'Image2.6',model_type:'image',provider:'apiyi',
    input_types:['text'],output_types:['image'],default_params:{},pricing_config:{},
    capabilities:{modes:['text_to_image'],max_reference_images:0,resolutions:['2k'],ratios:['1:1'],output_formats:['png','gif']}
   },{
    id:1022,code:'gpt-image-2-6-image-edit',name:'Image2.6',model_type:'image',provider:'apiyi',
    input_types:['text','image'],output_types:['image'],default_params:{},pricing_config:{},
    capabilities:{modes:['image_edit'],max_reference_images:16,resolutions:['2k'],ratios:['1:1'],output_formats:['png','gif']}
   }]}})
   if(p.endsWith('/quote-node'))return ok({quoted_point:56,expires_at:new Date(Date.now()+60000).toISOString()})
   if(p==='/api/canvas/prompt/check')return ok({allowed:true})
   if(p==='/api/assets/library'||p==='/api/upload/assets')return ok({records:[],total:0})
   if(p==='/api/assets/folders'||p==='/api/upload/asset-folders')return ok({folders:[]})
   if(p.startsWith('/api/ark-portrait-assets'))return route.fulfill({json:{items:[],total:0}})
   return ok({})
  })
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message))
  await page.goto(base+'/canvas?workflow=21')
  await page.locator('[data-node-id="upload"]').click({timeout:15000})
  assert.equal(await page.locator('.canvas-sticker-option input[type=checkbox]').isChecked(),false)
  await page.getByRole('button',{name:'开始生成',exact:true}).click()
  try { await page.waitForFunction(()=>{
   const el=document.querySelector('[data-node-id="upload"]');let vm=el?.__vueParentComponent
   while(vm&&!vm.setupState.nodes)vm=vm.parent
   return vm?.proxy.nodes.some(n=>n.taskId==='GT-one'&&n.status==='succeeded')
  },null,{timeout:15000}) } catch(e){console.error(JSON.stringify({paths,errors,live:await page.evaluate(()=>{let vm=document.querySelector('[data-node-id="upload"]').__vueParentComponent;while(vm&&!vm.setupState.nodes)vm=vm.parent;return {nodes:JSON.parse(JSON.stringify(vm.proxy.nodes)),notice:vm.proxy.canvasConflictNotice}}),doc,body:(await page.locator('body').innerText()).slice(-1600)},null,2));throw e}
  const inspect=()=>page.evaluate(()=>{
   let vm=document.querySelector('[data-node-id="upload"]').__vueParentComponent
   while(vm&&!vm.setupState.nodes)vm=vm.parent
   return vm.proxy.nodes.map(n=>({id:n.id,url:n.outputUrl,taskId:n.taskId}))
  })
  let nodes=await inspect()
  assert.equal(runs.length,1)
  assert.equal(nodes.length,2)
  assert.equal(nodes.filter(n=>n.url===output.output_url).length,1)
  assert.equal(nodes.find(n=>n.id==='upload').url,'/api/upload/content/1')
  await page.waitForTimeout(1200)
  await page.reload()
  await page.locator(`[data-node-id="${runs[0].node_id}"]`).waitFor({timeout:15000})
  nodes=await inspect()
  assert.equal(nodes.length,2)
  assert.equal(nodes.filter(n=>n.url===output.output_url).length,1)
  assert.equal(nodes.find(n=>n.id==='upload').url,'/api/upload/content/1')
  assert.equal(runs.length,1,'refresh must not submit another paid generation')
  assert.deepEqual(errors,[])
  console.log('PASS: Image2.6 PNG checkbox, persisted target, source reference, one generated node and refresh recovery')
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
