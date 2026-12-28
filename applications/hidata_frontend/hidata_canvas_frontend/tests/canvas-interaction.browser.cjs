// Local browser regression: real Canvas rendering with isolated API contract fixtures.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.CANVAS_TEST_URL || 'http://127.0.0.1:5299'
;(async () => {
 const browser = await chromium.launch({ headless:true, ...(process.env.CHROME_EXECUTABLE ? {executablePath:process.env.CHROME_EXECUTABLE} : {}) })
 try {
  const context=await browser.newContext({viewport:{width:1440,height:950}})
  await context.addInitScript(()=>localStorage.setItem('user',JSON.stringify({id:1,username:'Merge QA',point:100000})))
  const production = process.env.CANVAS_TEST_PRODUCTION === '1'
  let doc={id:21,revision:1,title:'Canonical generation',nodes:[{id:'image',type:'image',name:'Image',x:100,y:100,status:'idle',inputs:{prompt:'A red cube'},outputs:{},config:{model:'Image2.5',resolution:'2k',ratio:'16:9',imageEditMode:'generate'},data:{promptDraft:'A red cube',skillModelManual:true},inputPorts:[],outputPorts:[]}],edges:[],viewport:{x:0,y:0,zoom:1}}
  doc.nodes.push(...Array.from({length:79},(_,i)=>({...structuredClone(doc.nodes[0]),id:`node-${i}`,name:`Node ${i}`,x:700+(i%10)*450,y:100+Math.floor(i/10)*500})))
  doc.edges=doc.nodes.slice(1).map(n=>({id:`edge-${n.id}`,source:'image',target:n.id,sourceOutput:'image_url',targetInput:'reference_images'}))
  if(production) Object.assign(doc,{save_epoch:'0',save_merge_supported:true,save_delta_supported:true,title_token:'title-1',save_tokens:Object.fromEntries(doc.nodes.map(n=>[n.id,{token:`token-${n.id}`,groups:Object.fromEntries(['position','prompt','config','presentation','media'].map(group=>[group,`token-${n.id}-${group}`]))}]))})
  const runs=[], errors=[], failures=[], requests=[]
  await context.route('**/*',async route=>{
   const q=route.request(),url=new URL(q.url()),p=url.pathname
   if(url.origin!==new URL(base).origin)return route.abort()
   if(!p.startsWith('/api/'))return route.continue()
   requests.push(`${q.method()} ${p}`)
   const ok=data=>route.fulfill({json:{code:200,success:true,data}})
   if(p==='/api/auth/me')return ok(production?{id:1,username:'Merge QA',point:100000}:{user:{id:1,username:'Merge QA',point:100000},profile:{}})
   if(p==='/api/billing/points/overview')return route.fulfill({json:{balance:100000,frozen_balance:0,total_consumed:0}})
   if(p===(production?'/api/canvas/workflows/21':'/api/canvas/21'))return ok(doc)
   if(p===(production?'/api/canvas/workflows':'/api/canvas')&&q.method()==='POST'){
    const sent=q.postDataJSON();assert.equal(String(sent.id),'21');assert.equal(sent.revision,production?undefined:doc.revision)
    doc={...doc,...sent,revision:doc.revision+1};return ok(doc)
   }
   if(p===(production?'/api/canvas/workflows/run-node':'/api/canvas/run-node')){
    const sent=q.postDataJSON();runs.push(sent);assert.equal(sent.node_id,'image');assert.equal(sent.revision,production?undefined:doc.revision)
    assert.equal(sent.nodes.find(n=>n.id==='image').inputs.model,'gpt-image-2-5-text-to-image')
    return ok({canvas_id:'21',workflow_id:'21',revision:++doc.revision,task_id:'task-one',status:'running'})
   }
   if(p===(production?'/api/canvas/workflows/run-node-tasks/task-one':'/api/canvas/tasks/task-one'))return ok({canvas_id:'21',workflow_id:'21',task_id:'task-one',status:'running',progress:25})
   if(p==='/api/ai/models')return route.fulfill({json:{items:[{id:1,code:'gpt-image-2-5-text-to-image',name:'GPT Image 2.5',model_type:'image',input_types:['text'],output_types:['image'],default_params:{},pricing_config:{},capabilities:{modes:['text_to_image'],max_reference_images:16,resolutions:['2k'],ratios:['16:9']}}]}})
   if(p==='/api/assets/library')return ok({records:[],total:0})
   if(p==='/api/assets/folders')return ok({folders:[]})
   if(p.endsWith('/quote-node'))return ok({quoted_point:56,expires_at:new Date(Date.now()+60000).toISOString()})
   if(p==='/api/canvas/prompt/check')return ok({allowed:true})
   if(p.startsWith('/api/ark-portrait-assets'))return route.fulfill({json:{items:[],total:0,offset:0,limit:100}})
   if(p==='/api/generation/pricing-policy')return ok({})
   if(p.startsWith('/api/generation/submissions/'))return route.fulfill({status:404,json:{detail:'missing'}})
   return ok({})
  })
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.on('console',m=>{if(m.type()==='error')failures.push(m.text())})
  await page.goto(base+(production?'/canvas?workflow=21':'/canvas/21'));await page.locator('[data-node-id="image"]').click({timeout:15000})
  // Let the independent quote debounce and response settle before counting
  // renders attributable to the connection preview.
  if (!production) await page.waitForFunction(() =>
    document.querySelector('.creator-home__submit')?.disabled === false
  )
  // Observe the actual page render lifecycle while dragging across 80 nodes / 79 edges.
  const performanceResult = await page.evaluate(async () => {
    let instance = document.querySelector('[data-node-id="image"]').__vueParentComponent
    while (instance && !instance.setupState.startEdgeConnect) instance = instance.parent
    if (!instance) throw new Error('Canvas instance not found')
    const vm = instance.proxy
    const frame = () => new Promise(resolve => requestAnimationFrame(resolve))
    const port = document.querySelector('[data-node-id="image"] .tap-port-out')
    const rect = port.getBoundingClientRect()
    const x = rect.x + rect.width / 2, y = rect.y + rect.height / 2
    port.dispatchEvent(new PointerEvent('pointerdown', {bubbles:true,clientX:x,clientY:y}))
    window.dispatchEvent(new PointerEvent('pointermove', {clientX:x+20,clientY:y+20}))
    await frame(); await frame()
    let renders = 0, edgeCalculations = 0
    const observe = () => renders++
    ;(instance.bu ||= []).push(observe)
    const original = instance.setupState.calculateEdgePath
    instance.setupState.calculateEdgePath = (...args) => { edgeCalculations++; return original(...args) }
    const durations=[]
    for(let i=0;i<20;i++) {
      const start = performance.now()
      for(let j=0;j<10;j++) window.dispatchEvent(new PointerEvent('pointermove', {clientX:x+40+i*2+j/10,clientY:y+40+i}))
      await frame(); await frame()
      durations.push(performance.now()-start)
    }
    const preview = document.querySelector('.canvas-edges path[stroke-dasharray]')
    const visible = Boolean(preview?.getAttribute('d'))
    instance.bu.splice(instance.bu.indexOf(observe),1)
    instance.setupState.calculateEdgePath = original
    window.dispatchEvent(new PointerEvent('pointerup',{clientX:5,clientY:5}))
    await frame(); await frame()
    return {renders,edgeCalculations,visible,averageTwoFramesMs:durations.reduce((a,b)=>a+b)/durations.length}
  })
  console.log('Connection drag:',JSON.stringify(performanceResult))
  const connectionResult=await page.evaluate(async () => {
    let instance=document.querySelector('[data-node-id="image"]').__vueParentComponent
    while(instance&&!instance.setupState.startEdgeConnect) instance=instance.parent
    const vm=instance.proxy, frame=()=>new Promise(resolve=>requestAnimationFrame(resolve))
    const port=document.querySelector('[data-node-id="node-0"] .tap-port-out')
    const r=port.getBoundingClientRect(), target=document.querySelector('[data-node-id="image"] .tap-empty-shell').getBoundingClientRect()
    const start=()=>port.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true,clientX:r.x+r.width/2,clientY:r.y+r.height/2}))
    const move=()=>window.dispatchEvent(new PointerEvent('pointermove',{clientX:target.x+100,clientY:target.y+100}))
    const preview=()=>document.querySelector('.canvas-edges path[stroke-dasharray]')?.getAttribute('d')
    const initial=vm.edges.length
    for(const event of ['pointercancel','blur']) {
      start();move();window.dispatchEvent(new Event(event));await frame();await frame()
      if(preview()) throw new Error(`ghost preview after ${event}`)
      if(vm.edges.length!==initial) throw new Error(`edge created by ${event}`)
    }
    start();move()
    // Release before the animation frame: use the real release target, not the last painted point.
    window.dispatchEvent(new PointerEvent('pointerup',{clientX:target.x+100,clientY:target.y+100}))
    await frame();await frame()
    const edge=vm.edges.find(e=>e.source==='node-0'&&e.target==='image')
    start();move();window.dispatchEvent(new PointerEvent('pointerup',{clientX:target.x+100,clientY:target.y+100}))
    await frame();await frame()
    return {added:vm.edges.length-initial,edge:edge&&{source:edge.source,target:edge.target,targetInput:edge.targetInput},ghost:Boolean(preview())}
  })
  assert.deepEqual(connectionResult,{added:1,edge:{source:'node-0',target:'image',targetInput:'reference_images'},ghost:false})
  await page.locator('[data-node-id="image"]').click()
  const generate=page.getByRole('button',{name:'开始生成',exact:true});await generate.waitFor({timeout:10000})
  await generate.click()
  for(let i=0;i<120&&!runs.length;i++)await page.waitForTimeout(100)
  if(!runs.length) console.error({requests,errors,consoleErrors:failures,notices:await page.locator('.el-message').allTextContents(),nodeText:await page.locator('[data-node-id="image"]').innerText()})
  assert.equal(runs.length,1,'one canonical paid dispatch after save acknowledgement')
  await page.locator('[data-node-id="image"].is-running').waitFor()
  const editor=page.getByRole('textbox',{name:'生成提示词'})
  const promptVisible=await editor.isVisible()
  console.log('Running prompt visible:',promptVisible)
  assert.equal(promptVisible,true,'running node must keep its prompt visible')
  assert.match(await editor.innerText(),/A red cube/)
  await page.getByRole('button',{name:'展开输入框',exact:true}).click()
  assert.equal(await page.getByRole('button',{name:'收起输入框',exact:true}).getAttribute('aria-expanded'),'true')
  assert.equal(await page.locator('.creator-home__submit').isDisabled(),true,'running task cannot be submitted twice')
  await page.locator('.tap-prompt-card').dispatchEvent('submit')
  await page.waitForTimeout(100)
  assert.equal(runs.length,1,'Enter/form submission must not duplicate a running task')
  await page.evaluate(async () => {
    let instance=document.querySelector('[data-node-id="image"]').__vueParentComponent
    while(instance&&!instance.setupState.selectNode) instance=instance.parent
    instance.proxy.selectNode('node-0')
    await new Promise(resolve=>requestAnimationFrame(resolve))
    instance.proxy.selectNode('image')
  })
  await editor.waitFor()
  assert.match(await editor.innerText(),/A red cube/,'running prompt can be reopened after selecting another node')

  assert.equal(performanceResult.visible,true,'preview still follows the pointer')
  assert.equal(performanceResult.renders,0,'pointer movement must not re-render the entire Canvas')
  assert.equal(performanceResult.edgeCalculations,0,'pointer movement must not recalculate existing edges')
  assert.deepEqual(errors,[])
  console.log('PASS Canvas interaction: isolated preview, visible running prompt, expand and duplicate-submit guard')
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
