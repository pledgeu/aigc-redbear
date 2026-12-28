// Offline UI regression: thumbnail clicks preserve named references in serialized prompts.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.CANVAS_TEST_URL || 'http://127.0.0.1:5294'
;(async () => {
 const browser = await chromium.launch({ headless:true, ...(process.env.CHROME_EXECUTABLE ? {executablePath:process.env.CHROME_EXECUTABLE} : {}) })
 try {
  const context=await browser.newContext({viewport:{width:1440,height:950}})
  await context.addInitScript(()=>localStorage.setItem('user',JSON.stringify({id:1,username:'Merge QA',point:100000})))
  const sourceUrl = '/api/upload/content/1'
  const makeNode = (id, type, x, extra = {}) => ({ id, type, name:id, x, y:100, status:'idle', inputs:{}, outputs:{}, config:{}, data:{}, inputPorts:[], outputPorts:[], ...extra })
  let doc = { id:21, revision:1, title:'Named reference QA', nodes:[
    makeNode('person', 'image', 50, { name:'林晚_冬棉装', status:'succeeded', outputUrl:sourceUrl, outputs:{ image_url:sourceUrl, file_id:1 }, data:{ src:sourceUrl, fileId:1, fileName:'林晚_冬棉装' } }),
    makeNode('video', 'video', 500, { inputs:{ prompt:'出场人物：', reference_images:[sourceUrl] }, config:{ model:'seedance2.5（备用）', resolution:'480p', ratio:'9:16', duration:5, generation_mode:'omni_reference', generation_mode_manual:true }, data:{ promptDraft:'出场人物：', skillModelManual:true } })
  ], edges:[{ id:'edge', source:'person', target:'video', sourceOutput:'image_url', targetInput:'reference_images' }], viewport:{ x:100, y:80, zoom:0.65 } }

  const errors=[]
  await context.route('**/*',async route=>{
   const q=route.request(),url=new URL(q.url()),p=url.pathname
   if(url.origin!==new URL(base).origin)return route.abort()
   if(!p.startsWith('/api/'))return route.continue()
   if(p===sourceUrl)return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=','base64')})
   const ok=data=>route.fulfill({json:{code:200,success:true,data}})
   if(p==='/api/auth/me')return ok({user:{id:1,username:'Merge QA',point:100000},profile:{}})
   if(p==='/api/billing/points/overview')return route.fulfill({json:{balance:100000,frozen_balance:0,total_consumed:0}})
   if(p==='/api/canvas/21')return ok(doc)
   if(p==='/api/canvas'&&q.method()==='POST'){
    const sent=q.postDataJSON();assert.equal(sent.id,'21');assert.equal(sent.revision,doc.revision);assert.equal(sent.save_guard,undefined)
    doc={...doc,...sent,revision:doc.revision+1};return ok(doc)
   }
   if(p==='/api/canvas/run-node')throw new Error('UI reference regression must not submit a generation task')
   if(p==='/api/ai/models')return route.fulfill({json:{items:[{id:1,code:'xiaojuzi-seedance-2-5-stable',name:'seedance2.5（备用）',model_type:'video',input_types:['text','image','audio'],output_types:['video'],default_params:{},pricing_config:{},capabilities:{modes:['text_to_video','image_to_video','reference_to_video'],max_reference_images:30,max_reference_audios:10,max_reference_videos:0,resolutions:['480p'],ratios:['9:16'],durations:[5]}}]}})
   if(p==='/api/assets/library')return ok({records:[],total:0})
   if(p==='/api/assets/folders')return ok({folders:[]})
   if(p==='/api/canvas/prompt/check')return ok({allowed:true})
   if(p.startsWith('/api/ark-portrait-assets'))return route.fulfill({json:{items:[],total:0,offset:0,limit:100}})
   if(p==='/api/generation/pricing-policy')return ok({})
   if(p.startsWith('/api/generation/submissions/'))return route.fulfill({status:404,json:{detail:'missing'}})
   return ok({})
  })
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
  await page.goto(base+'/canvas/21');await page.locator('[data-node-id="video"]').click({timeout:15000})
  const editor=page.locator('.canvas-prompt-rich-editor[contenteditable="true"]').first()
  await editor.waitFor()
  await editor.click()
  await page.keyboard.press('End')
  const thumbnail=page.locator('.canvas-video-ref-thumb').first()
  await thumbnail.click()
  assert.equal(await editor.locator('.canvas-prompt-mention b').innerText(),'@林晚_冬棉装')
  assert.equal(await editor.locator('.canvas-prompt-mention').count(),1)
  const parsed=await editor.evaluate(async element=>{
    const document=await import('/src/features/canvas/model/prompt-document.ts')
    return document.parseCanvasPrompt(document.readPromptFromEditorNode(element),()=>undefined)
  })
  assert.equal(parsed.cleanPrompt,'出场人物：@林晚_冬棉装')
  assert.deepEqual(parsed.mentions,[{label:'林晚_冬棉装',nodeId:'person',kind:'image'}])
  assert.deepEqual(errors,[])
  console.log('PASS browser: thumbnail insertion without typed @, visible named chip, exact serialized prompt and source ID')
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
