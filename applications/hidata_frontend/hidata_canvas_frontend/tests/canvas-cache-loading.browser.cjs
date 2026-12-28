// Offline regression against the real page; no production requests or generation.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const base = process.env.CANVAS_TEST_URL || 'http://127.0.0.1:5299'
const canvasPath = process.env.CANVAS_TEST_LEGACY === '1' ? '/api/canvas/workflows' : '/api/canvas'
;(async () => {
 const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_EXECUTABLE })
 try {
  const context = await browser.newContext({ viewport: {width:1440,height:950} })
  await context.addInitScript(() => localStorage.setItem('user', JSON.stringify({id:18,username:'cache-fixture',point:100})))
  const nodes = Array.from({length:40}, (_,i) => ({id:`image-${i}`,type:'image',name:`Image ${i}`,x:(i%8)*400,y:Math.floor(i/8)*400,status:'idle',inputs:{},outputs:{},config:{},data:{},outputUrl:`/api/upload/content/${i+1}`,inputPorts:[],outputPorts:[]}))
  nodes.push(...Array.from({length:360},(_,i)=>({...nodes[0],id:`offscreen-${i}`,x:20000+i*400,data:{promptDraft:'cached prompt '.repeat(250)}})))
  nodes.push(...Array.from({length:12},(_,i)=>({...nodes[0],id:`video-${i}`,type:'video',x:(i%8)*400,y:2100+Math.floor(i/8)*400,outputUrl:`/api/upload/content/video-${i}`,data:{}})))
  const doc = {id:'cache-fixture',revision:1,title:'Large media cache',nodes,edges:[],viewport:{x:100,y:80,zoom:0.2}}
  const errors = [], mediaRequests = [], originalVideoRequests = [], canvasRequests = []
  let holdDocument=false, releaseDocument
  let documentWait=Promise.resolve()
  await context.route('**/*', async route => {
   const req=route.request(), url=new URL(req.url()), p=url.pathname
   if(url.origin!==new URL(base).origin) return route.abort()
   if(!p.startsWith('/api/')) return route.continue()
   if(p.startsWith('/api/canvas')) canvasRequests.push(`${req.method()} ${p}`)
   const ok=data=>route.fulfill({json:{code:200,success:true,data}})
   if(p.startsWith('/api/upload/content/')) { if(p.includes('/video-') && !url.searchParams.has('thumbnail')) {originalVideoRequests.push(p);return route.fulfill({status:204})};mediaRequests.push(url.href); return route.fulfill({contentType:'image/png',body:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=','base64')}) }
   if(p==='/api/auth/me') return ok({id:18,username:'cache-fixture',point:100,user:{id:18,username:'cache-fixture',point:100},profile:{}})
   if(p===`${canvasPath}/cache-fixture`) { if(holdDocument) await documentWait; return ok(doc) }
   if(p===canvasPath && req.method()==='POST') return ok({...doc,...req.postDataJSON()})
   if(p==='/api/billing/points/overview') return route.fulfill({json:{balance:100}})
   if(p==='/api/ai/models') return route.fulfill({json:{items:[]}})
   if(p==='/api/assets/library') return ok({records:[],total:0})
   if(p==='/api/assets/folders') return ok({folders:[]})
   if(p.startsWith('/api/ark-portrait-assets')) return route.fulfill({json:{items:[],total:0}})
   return ok({})
  })
  const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message))
  await page.goto(base+'/canvas?workflow=cache-fixture')
  await page.waitForFunction(() => document.querySelectorAll('img[data-local-asset]').length===40 && [...document.querySelectorAll('img[data-local-asset]')].every(i=>i.naturalWidth>0), null, {timeout:20000})
  await page.waitForTimeout(1200)
  const result = await page.evaluate(async () => {
   let instance=document.querySelector('[data-node-id]').__vueParentComponent
   while(instance && !instance.setupState.handleMediaMetadataLoaded) instance=instance.parent
   if(!instance) throw Error('Canvas handler missing')
   const vm=instance.proxy, original=Storage.prototype.setItem
   let writes=0
   Storage.prototype.setItem=function(key,value){if(key.includes('canvas') && key.includes('draft')) writes++;return original.call(this,key,value)}
   const started=performance.now()
   try {
    for(const node of vm.nodes.filter(n=>n.type==='image' && !n.id.startsWith('offscreen-'))) {
     node.data={...node.data,mediaAspectRatio:0}
     const img=document.querySelector(`[data-node-id="${node.id}"] img[data-local-asset]`)
     vm.handleMediaMetadataLoaded(node,{currentTarget:img})
    }
    const synchronousWrites=writes, burstMs=performance.now()-started
    await new Promise(resolve=>setTimeout(resolve,1100))
    return {synchronousWrites,totalWrites:writes,burstMs,nodes:vm.nodes.length,dimensionsUpdated:vm.nodes.filter(n=>n.id.startsWith('image-')).every(n=>n.data.mediaAspectRatio===1)}
   } finally {Storage.prototype.setItem=original}
  })
  console.log(JSON.stringify({metadataBurst:result,mediaRequests:mediaRequests.length,errors}))
  assert.equal(result.synchronousWrites,0,'media metadata must not serialize the whole draft once per loaded asset')
  assert.ok(result.totalWrites<=4,'burst must coalesce into a bounded number of durable draft copies')
  assert.equal(result.dimensionsUpdated,true)
  assert.equal(result.nodes,412)
  assert.deepEqual(originalVideoRequests,[],'idle video cards should load posters, not original video bodies')
  const videos=page.locator('.tap-video-empty > video')
  assert.equal(await videos.count(),12)
  assert.deepEqual(await videos.evaluateAll(items=>items.map(v=>v.preload)),Array(12).fill('none'))
  await page.evaluate(()=>{
   let instance=document.querySelector('[data-node-id]').__vueParentComponent
   while(instance && !instance.setupState.selectNode) instance=instance.parent
   instance.proxy.selectNode('video-0')
  })
  await page.waitForFunction(()=>document.querySelector('[data-node-id="video-0"] video')?.preload==='metadata')
  await page.waitForTimeout(300)
  assert.ok(originalVideoRequests.length>0,'selecting video enables metadata loading')
  assert.ok(originalVideoRequests.every(p=>p.endsWith('/video-0')),'unselected video bodies remain deferred')
  const flushed = await page.evaluate(() => {
   let instance=document.querySelector('[data-node-id]').__vueParentComponent
   while(instance && !instance.setupState.handleMediaMetadataLoaded) instance=instance.parent
   const node=instance.proxy.nodes.find(n=>n.id==='image-0')
   node.name='Unsaved title retained at pagehide'
   node.data.mediaAspectRatio=0
   instance.proxy.handleMediaMetadataLoaded(node,{currentTarget:document.querySelector('[data-node-id="image-0"] img[data-local-asset]')})
   window.dispatchEvent(new Event('pagehide'))
   return Object.keys(localStorage).filter(k=>k.includes('draft')).map(k=>{try{return JSON.parse(localStorage.getItem(k))}catch{return null}}).some(d=>d?.workflowId==='cache-fixture' && d.nodes?.length===412 && d.nodes.some(n=>n.id==='image-0' && n.name==='Unsaved title retained at pagehide' && n.data.mediaAspectRatio===1))
  })
  assert.equal(flushed,true,'leaving before the debounce flushes pending metadata and edits durably')
  // Reload with the cloud response held: the owned durable cache must render first.
  holdDocument=true;documentWait=new Promise(resolve=>{releaseDocument=resolve})
  await page.reload({waitUntil:'domcontentloaded'})
  await page.locator('[data-node-id="image-0"]').waitFor({timeout:10000})
  assert.equal(holdDocument,true)
  holdDocument=false;releaseDocument()
  await page.waitForTimeout(400)
  assert.deepEqual(errors,[])
  assert.ok(canvasRequests.includes(`GET ${canvasPath}/cache-fixture`))
  assert.ok(canvasRequests.includes(`POST ${canvasPath}`))
  assert.ok(canvasRequests.every(p=>!p.includes('run-node')),'loading must never dispatch generation')
  console.log(JSON.stringify({warmCacheBeforeCloud:true,idleOriginalVideoRequests:0,selectedVideoRequests:originalVideoRequests.length,graphBytes:Buffer.byteLength(JSON.stringify(doc))}))
 } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
