// Run with Vite --mode integration. All service boundaries are local contract fixtures.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
const {chromium}=createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE||'playwright')
const base=process.env.CANVAS_TEST_URL||'http://127.0.0.1:5297', production=process.env.CANVAS_TEST_PRODUCTION==='1'
const browser=await chromium.launch({channel:'chrome',headless:true})
try {
 const context=await browser.newContext({viewport:{width:1440,height:1000}})
 await context.addInitScript(()=>localStorage.setItem('user',JSON.stringify({id:1,username:'Recovery QA',point:1000})))
 const page=await context.newPage(), errors=[];page.on('pageerror',e=>errors.push(e.message))
 const fixture=Buffer.from(await page.evaluate(()=>{const c=document.createElement('canvas');c.width=c.height=300;const x=c.getContext('2d');x.fillStyle='#4488ff';x.fillRect(0,0,300,300);x.fillStyle='#ff4488';x.fillRect(200,200,100,100);return c.toDataURL().split(',')[1]}),'base64')
 const node=(id,x,extra={})=>({id,type:'image',name:id,x,y:100,status:'succeeded',inputs:{},outputs:{},config:{model:'',ratio:'1:1'},data:{},inputPorts:[],outputPorts:[],...extra})
 const lost=(id,x,recovery=false)=>node(id,x,{status:'failed',data:{uploadPending:true,gridCutSourceId:'source',gridCutRows:3,gridCutColumns:3,gridCutRow:3,gridCutColumn:3,...(recovery?{uploadRecoveryId:'missing-backup',uploadIdentityVersion:1}:{})}})
 let doc={id:'21',revision:1,title:'切片恢复验收',nodes:[node('source',100,{outputUrl:'/api/upload/content/1',outputs:{image_url:'/api/upload/content/1'},data:{src:'/api/upload/content/1'}}),lost('legacy-tile',500),lost('missing-backup-tile',900,true)],edges:[{id:'edge1',source:'source',target:'legacy-tile'},{id:'edge2',source:'source',target:'missing-backup-tile'}],viewport:{x:0,y:0,zoom:1}}
 const originalEdges=structuredClone(doc.edges),uploaded=new Map(),requests=[]
 await context.route('**/api/**',async route=>{
  const request=route.request(),url=new URL(request.url()),path=url.pathname;if(!path.startsWith('/api/'))return route.continue();requests.push(path)
  const ok=data=>route.fulfill({json:{code:200,success:true,data}})
  if(path==='/api/auth/me')return ok(production?{id:1,username:'Recovery QA',point:1000}:{user:{id:1,username:'Recovery QA',point:1000},profile:{}})
  if(path==='/api/billing/points/overview')return route.fulfill({json:{balance:1000,frozen_balance:0}})
  if(path===(production?'/api/canvas/workflows/21':'/api/canvas/21'))return ok(doc)
  if(path===(production?'/api/canvas/workflows':'/api/canvas')&&request.method()==='POST'){doc={...doc,...request.postDataJSON(),revision:doc.revision+1};return ok(doc)}
  if(path==='/api/upload/reference'){
   const body=request.postDataBuffer()
   for(const field of ['file','node_id','upload_recovery_id',production?'workflow_id':'canvas_id'])assert.ok(body.includes(Buffer.from(`name="${field}"`)),field)
   const marker='Content-Type: image/png\r\n\r\n',start=body.indexOf(Buffer.from(marker))+marker.length,end=body.indexOf(Buffer.from('\r\n--'),start),file=body.subarray(start,end)
   assert.equal(file.subarray(1,4).toString(),'PNG')
   const id=100+uploaded.size;uploaded.set(id,file)
   return ok({file_id:id,url:`/api/upload/content/${id}`,filename:'restored.png',content_type:'image/png',size:file.length})
  }
  if(path.startsWith('/api/upload/')){const id=Number((url.searchParams.get('url')||path).split('/').pop());return route.fulfill({contentType:'image/png',body:uploaded.get(id)||fixture})}
  if(path==='/api/ai/models')return route.fulfill({json:{items:[]}})
  if(path==='/api/assets/library')return ok({records:[],total:0})
  if(path==='/api/assets/folders')return ok({folders:[]})
  if(path.startsWith('/api/ark-portrait-assets'))return route.fulfill({json:{items:[],total:0}})
  return ok({})
 })
 await page.goto(base+(production?'/canvas?workflow=21':'/canvas/21'))
 for(const id of ['legacy-tile','missing-backup-tile']) {
  const tile=page.locator(`[data-node-id="${id}"]`), button=tile.getByRole('button',{name:'从原图恢复'})
  await button.waitFor({timeout:20000})
  const shell=await tile.locator('.tap-image-empty').boundingBox(), bounds=await button.boundingBox()
  assert.ok(Math.abs(bounds.x+bounds.width/2-shell.x-shell.width/2)<2,'recovery button is horizontally centered')
  assert.ok(Math.abs(bounds.y+bounds.height/2-shell.y-shell.height/2)<2,'recovery button is vertically centered')
  assert.match(await button.getAttribute('title'),/不调用模型、不消耗生成积分/)
  await button.click()
 }
 for(let i=0;i<100&&!doc.nodes.every(n=>n.outputUrl?.startsWith('/api/upload/content/'));i++)await page.waitForTimeout(100)
 assert.equal(uploaded.size,2);assert.equal(doc.nodes.length,3)
 assert.deepEqual(doc.edges.map(e=>({id:e.id,source:e.source,target:e.target})),originalEdges)
 assert.ok(doc.nodes.every(n=>n.status==='succeeded'&&!n.data.uploadPending))
 assert.ok(!requests.some(p=>/run-node|\/generate|\/generation\/tasks/.test(p)))
 await page.reload()
 for(const id of ['legacy-tile','missing-backup-tile']){
  const img=page.locator(`[data-node-id="${id}"] img`).first();await img.waitFor()
  const actual=await img.evaluate(async img=>{await img.decode();const c=document.createElement('canvas');c.width=img.naturalWidth;c.height=img.naturalHeight;const ctx=c.getContext('2d');ctx.drawImage(img,0,0);return {width:c.width,height:c.height,pixel:[...ctx.getImageData(50,50,1,1).data]}})
  assert.deepEqual(actual,{width:100,height:100,pixel:[255,68,136,255]})
 }
 assert.deepEqual(errors,[])
 console.log(`PASS ${production?'production':'development'}: legacy/missing-backup restore, exact pixels, upload identity, save/reload, edges preserved, no paid requests`)
} finally {await browser.close()}
