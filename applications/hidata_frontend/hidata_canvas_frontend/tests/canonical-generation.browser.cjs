// One local browser smoke: source UI dispatches through the canonical Canvas API.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.CANVAS_TEST_URL || 'http://127.0.0.1:5294'
;(async () => {
 const browser = await chromium.launch({ headless:true, ...(process.env.CHROME_EXECUTABLE ? {executablePath:process.env.CHROME_EXECUTABLE} : {}) })
 try {
  const context=await browser.newContext({viewport:{width:1440,height:950}})
  await context.addInitScript(()=>localStorage.setItem('user',JSON.stringify({id:1,username:'Merge QA',point:100000})))
  let doc={id:21,revision:1,title:'Canonical generation',nodes:[{id:'image',type:'image',name:'Image',x:100,y:100,status:'idle',inputs:{prompt:'A red cube'},outputs:{},config:{model:'Image2.5',resolution:'2k',ratio:'16:9',imageEditMode:'generate'},data:{promptDraft:'A red cube',skillModelManual:true},inputPorts:[],outputPorts:[]}],edges:[],viewport:{x:150,y:80,zoom:0.65}}
  const runs=[], errors=[], failures=[]
  await context.route('**/*',async route=>{
   const q=route.request(),url=new URL(q.url()),p=url.pathname
   if(url.origin!==new URL(base).origin)return route.abort()
   if(!p.startsWith('/api/'))return route.continue()
   const ok=data=>route.fulfill({json:{code:200,success:true,data}})
   if(p==='/api/auth/me')return ok({user:{id:1,username:'Merge QA',point:100000},profile:{}})
   if(p==='/api/billing/points/overview')return route.fulfill({json:{balance:100000,frozen_balance:0,total_consumed:0}})
   if(p==='/api/canvas/21')return ok(doc)
   if(p==='/api/canvas'&&q.method()==='POST'){
    const sent=q.postDataJSON();assert.equal(sent.id,'21');assert.equal(sent.revision,doc.revision);assert.equal(sent.save_guard,undefined)
    doc={...doc,...sent,revision:doc.revision+1};return ok(doc)
   }
   if(p==='/api/canvas/run-node'){
    const sent=q.postDataJSON();runs.push(sent);assert.equal(sent.node_id,'image');assert.equal(sent.revision,doc.revision)
    assert.equal(sent.nodes.find(n=>n.id==='image').inputs.model,'gpt-image-2-5-text-to-image')
    return ok({canvas_id:'21',revision:++doc.revision,task_id:'task-one',status:'running'})
   }
   if(p==='/api/canvas/tasks/task-one')return ok({canvas_id:'21',task_id:'task-one',status:'running',progress:25})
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
  await page.goto(base+'/canvas/21');await page.locator('[data-node-id="image"]').click({timeout:15000})
  const generate=page.getByRole('button',{name:'开始生成',exact:true});await generate.waitFor({timeout:10000})
  await generate.click()
  for(let i=0;i<120&&!runs.length;i++)await page.waitForTimeout(100)
  if(!runs.length)console.error('UI',await page.locator('body').innerText(),'errors',errors,'console',failures)
  assert.equal(runs.length,1,'one canonical paid dispatch after save acknowledgement')
  assert.deepEqual(errors,[])
  console.log('PASS canonical Canvas: current-user envelope, balance, save revision, model code and one dispatch')
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
