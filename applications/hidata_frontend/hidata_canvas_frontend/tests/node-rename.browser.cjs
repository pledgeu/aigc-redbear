// Drive the actual rename controls; keep network and persistence at their API seam.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.CANVAS_TEST_URL || 'http://127.0.0.1:5331'
const canvasApi = process.env.CANVAS_TEST_LEGACY === '1' ? '/api/canvas/workflows' : '/api/canvas'
;(async () => {
 const browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_EXECUTABLE})
 try {
  const context = await browser.newContext({viewport:{width:1440,height:950}})
  await context.addInitScript(()=>localStorage.setItem('user',JSON.stringify({id:1,username:'rename-test',point:1000})))
  const nodes = ['image','video'].map((type,index)=>({id:`source-${type}`,type,name:`asset-${index}.bin`,x:50+index*500,y:100,status:'succeeded',inputs:{},outputs:{file_id:index+1,[`${type}_url`]:`/api/upload/content/${index+1}`},outputUrl:`/api/upload/content/${index+1}`,config:{},data:{fileId:index+1,fileName:`7f50c-${index}.bin`,src:`/api/upload/content/${index+1}`},inputPorts:[],outputPorts:[]}))
  const prompt='人物@{参考图:7f50c-0.bin|source-image}，动作@{参考视频:7f50c-1.bin|source-video}。'
  if(process.env.CANVAS_RENAME_RESTORED==='1'){
   nodes[0].name='2222';nodes[0].data.mediaName='reference-qa.png'
   nodes[1].name='3333';nodes[1].data.mediaName='old-video.mp4'
  }
  nodes.push({id:'target',type:'video',name:'Video',x:1050,y:100,status:'idle',inputs:{prompt},outputs:{},config:{},data:{promptDraft:prompt},inputPorts:[],outputPorts:[]})
  let doc={id:'rename-fixture',revision:1,title:'Rename references',nodes,edges:[
   {id:'edge-image',source:'source-image',target:'target',sourceOutput:'image_url',targetInput:'reference_images'},
   {id:'edge-video',source:'source-video',target:'target',sourceOutput:'video_url',targetInput:'video_urls'}
  ],viewport:{x:80,y:100,zoom:0.6}}
  const names=new Map([[1,'7f50c-0.bin'],[2,'7f50c-1.bin']]), updates=[], errors=[], paths=[]
  await context.route('**/*',async route=>{
   const q=route.request(),url=new URL(q.url()),p=url.pathname
   if(url.origin!==new URL(base).origin)return route.abort()
   if(!p.startsWith('/api/'))return route.continue()
   paths.push(`${q.method()} ${p}`)
   const ok=data=>route.fulfill({json:{code:200,success:true,data}})
   if(p.startsWith('/api/upload/content/'))return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=','base64')})
   if(p==='/api/auth/me')return ok({id:1,username:'rename-test',point:1000,user:{id:1,username:'rename-test',point:1000},profile:{}})
   if(p===`${canvasApi}/rename-fixture`)return ok(doc)
   if(p===canvasApi&&q.method()==='POST'){doc={...doc,...q.postDataJSON(),revision:doc.revision+1};return ok(doc)}
   if(p==='/api/assets/media/name'){
    const body=q.postDataJSON(),id=Number(body.url?.match(/content\/(\d+)/)?.[1]||body.file_id)
    if(body.name==='无权更名')return route.fulfill({status:403,json:{code:403,message:'无权修改素材'}})
    updates.push({...body,action:'rename',file_ids:[id]});names.set(id,body.name);return ok({file_id:id,name:body.name})
   }
   if(p==='/api/assets/library'||p==='/api/upload/assets')return ok({records:[...names].map(([id,name])=>({id,name,kind:id===1?'image':'video',url:`/api/upload/content/${id}`,thumbnail_url:`/api/upload/content/${id}`,source:'upload',folder_id:'',favorite:false})),total:2})
   if(p==='/api/ai/models')return route.fulfill({json:{items:[]}})
   if(p==='/api/billing/points/overview')return route.fulfill({json:{balance:1000}})
   if(p==='/api/assets/folders'||p==='/api/upload/asset-folders')return ok({folders:[]})
   if(p.startsWith('/api/ark-portrait-assets'))return route.fulfill({json:{items:[],total:0}})
   if(p.includes('run-node')||p.endsWith('/generation/tasks'))throw Error('Rename must not create generation tasks')
   return ok({})
  })
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message))
  await page.goto(base+'/canvas?workflow=rename-fixture')
  try {await page.locator('[data-node-id="source-image"]').waitFor({timeout:10000})}
  catch(error){console.log(JSON.stringify({url:page.url(),paths,errors,body:(await page.locator('body').innerText()).slice(0,1200)}));throw error}
  if(process.env.CANVAS_RENAME_RESTORED==='1'){
   await page.locator('[data-node-id="target"]').click()
   const editor=page.locator('.canvas-prompt-rich-editor[contenteditable="true"]').first()
   await editor.waitFor()
   assert.deepEqual(await editor.locator('.canvas-prompt-mention b').allTextContents(),['@2222','@3333'])
   const tokens=await editor.locator('.canvas-prompt-mention').evaluateAll(items=>items.map(e=>e.getAttribute('data-token')))
   assert.deepEqual(tokens,['@{参考图:2222|source-image}','@{参考视频:3333|source-video}'])
   await editor.click();await editor.press('End');await editor.pressSequentially('@')
   await page.locator('.canvas-mention-menu').waitFor()
   assert.ok((await page.locator('.canvas-mention-menu').innerText()).includes('2222'))
   await editor.press('Escape')
   console.log('PASS: restored numeric titles replace stale chips, serialized tokens and @ candidates without renaming again')
  }
  for(const [type,name,id] of [['image','红色冬衣女主',1],['video','女主走入雪景',2]]){
   await page.mouse.click(1390,900)
   const card=page.locator(`[data-node-id="source-${type}"]`)
   await card.locator('.tap-node-name-button').click()
   await card.locator('input[aria-label="节点名称"]').fill(name)
   await card.locator('input[aria-label="节点名称"]').press('Enter')
   await page.waitForTimeout(400)
   assert.ok(updates.some(u=>u.action==='rename'&&u.file_ids.includes(id)&&u.name===name),'Canvas rename must persist the same File identity through the asset API')
   assert.equal(await card.locator('.tap-node-name-button').innerText(),name)
   const state=await page.evaluate(nodeId=>{
    let vm=document.querySelector(`[data-node-id="${nodeId}"]`).__vueParentComponent
    while(vm&&!vm.setupState.nodes)vm=vm.parent
    const node=vm.proxy.nodes.find(n=>n.id===nodeId)
    return {name:node.name,fileName:node.data.fileName,fileId:node.data.fileId}
   },`source-${type}`)
   assert.deepEqual(state,{name,fileName:name,fileId:id})
   assert.equal(names.get(id),name)
  }
  await page.locator('[data-node-id="target"]').click()
  const editor=page.locator('.canvas-prompt-rich-editor[contenteditable="true"]').first()
  await editor.waitFor()
  const serialized=await editor.textContent()
  assert.ok((serialized||'').includes('@红色冬衣女主'))
  assert.ok((serialized||'').includes('@女主走入雪景'))
  const card=page.locator('[data-node-id="source-image"]')
  await page.mouse.click(1390,900)
  await card.locator('.tap-node-name-button').click()
  await card.locator('input[aria-label="节点名称"]').fill('无权更名')
  await card.locator('input[aria-label="节点名称"]').press('Enter')
  await page.waitForTimeout(200)
  await card.locator('input[aria-label="节点名称"]').press('Escape')
  assert.equal(await card.locator('.tap-node-name-button').innerText(),'红色冬衣女主')
  assert.equal(names.get(1),'红色冬衣女主','failed persistence must not claim local success')
  for(let attempt=0;attempt<50&&doc.nodes.find(n=>n.id==='source-image').name!=='红色冬衣女主';attempt++)await page.waitForTimeout(100)
  assert.equal(doc.nodes.find(n=>n.id==='source-image').name,'红色冬衣女主','the regular cloud-save path must persist the renamed node')
  await page.reload({waitUntil:'domcontentloaded'})
  await page.locator('[data-node-id="source-image"] .tap-node-name-button').waitFor()
  assert.equal(await page.locator('[data-node-id="source-image"] .tap-node-name-button').innerText(),'红色冬衣女主')
  assert.deepEqual(errors,[])
  console.log('PASS: actual image/video rename controls persist File mapping, reference names and reload state')
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
