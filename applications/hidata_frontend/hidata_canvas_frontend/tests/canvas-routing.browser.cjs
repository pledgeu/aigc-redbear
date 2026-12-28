// Run against local production builds. All model, account, quote and job APIs are intercepted.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const { fixture, graph, image, model } = require('./canvas-optimization.browser.cjs')
const baseline = process.env.CANVAS_MEASURE_ONLY === '1'
const legacy = process.env.CANVAS_TEST_LEGACY === '1'

async function measure(browser) {
  const doc = graph(401, true)
  for (const [i,n] of doc.nodes.entries()) {
    if (!i) continue
    n.x = i % 2 ? -6000 - i : 2500 + i
    n.y = i % 2 ? 1500 + i : -8500 - i
  }
  const models = [image, ...Array.from({length:94},(_,i)=>model('qa-image-'+i, 'image', image.capabilities)),
    { ...model('nano-banana-3-text-to-image','image',image.capabilities),name:'Nano Banana 3' }]
  const { context, page, calls, errors } = await fixture(browser, doc, models, {policy:true})
  try {
    const card = page.locator('[data-node-id="n0"]')
    await card.click()
    await page.waitForTimeout(650)
    const metrics = await page.evaluate(async()=>{
      const stage=document.querySelector('.canvas-stage')
      const frame=()=>new Promise(r=>requestAnimationFrame(r))
      let prev=await frame()
      const times=[]
      for(let i=0;i<30;i++){
        stage.dispatchEvent(new WheelEvent('wheel',{bubbles:true,cancelable:true,deltaX:i%2?4:-4,deltaY:i%2?3:-3}))
        const now=await frame()
        if(i>=4) times.push(now-prev)
        prev=now
      }
      times.sort((a,b)=>a-b)
      return { paths:document.querySelectorAll('.canvas-edges g path').length, p95:Math.round(times[Math.floor(times.length*.95)]*10)/10 }
    })
    const toggle = page.locator('.canvas-prompt-model >button')
    await toggle.click()
    const menu = page.locator('.canvas-prompt-model .creator-home__modelMenu')
    await menu.waitFor()
    await page.waitForTimeout(250)
    const search = menu.locator('input[type="search"]')
    metrics.menuRows = await menu.locator('.canvas-model-option-name').count()
    metrics.catalogRequests = calls.filter(c=>c.startsWith('/api/ai/models')).length
    metrics.search = await search.count()
    if (metrics.search) {
      await search.evaluate(input => {
        window.searchSubmits = 0
        input.form.addEventListener('submit', e => {
          window.searchSubmits++
          e.preventDefault()
          e.stopImmediatePropagation()
        }, { capture: true })
      })
      await search.fill('image')
      await search.press('Enter')
      metrics.searchSubmits = await page.evaluate(() => window.searchSubmits)
      if (!baseline) assert.ok(await search.isVisible(), 'ambiguous search keeps the picker open')
      if (!await search.isVisible()) await toggle.click()
      await search.fill('banana3')
      metrics.matches = await menu.locator('.canvas-model-option-name').count()
    }
    console.log(JSON.stringify({legacy,...metrics}))
    if (baseline) return
    assert.equal(metrics.searchSubmits,0,'search must not generate a paid task')
    assert.equal(metrics.paths,2)
    assert.equal(metrics.menuRows,20)
    assert.equal(metrics.matches,1)
    assert.ok(await search.evaluate(s=>document.activeElement===s))
    await search.press('ArrowDown')
    await page.keyboard.press('Enter')
    await menu.waitFor({state:'hidden',timeout:3000})
    assert.match(await toggle.innerText(),/Banana 3/)
    await toggle.click()
    await search.fill('Ｉｍａｇｅ ２.５')
    assert.equal(await menu.locator('.canvas-model-option-name').count(),1)
    await search.press('Escape')
    await menu.waitFor({state:'hidden',timeout:3000})
    assert.ok(await toggle.evaluate(b=>document.activeElement===b))
    assert.equal(calls.filter(c=>c.startsWith('/api/ai/models')).length,1)
    assert.deepEqual(errors,[])
  } finally {await context.close()}
}
async function missingMode(browser) {
  // The account only has the edit route. This text-only node may not use it.
  const doc=graph()
  doc.nodes[0].config.model='Nano Banana 3'
  const edit=model('nano-banana-3-image-edit','image',{modes:['image_edit']})
  const {context,page,calls,errors}=await fixture(browser,doc,[edit,image],{policy:true})
  try {
    await page.locator('[data-node-id="n0"]').click()
    await page.waitForTimeout(650)
    const toggle=page.locator('.canvas-prompt-model >button')
    const locked=await toggle.evaluate(b=>b.classList.contains('has-disabled-model'))
    const quotes=calls.filter(c=>c.endsWith('/quote-node')).length
    console.log(JSON.stringify({editOnlyAccount:true,locked,quotes}))
    if (baseline) return
    assert.ok(locked)
    assert.equal(quotes,0)
    await toggle.click()
    await page.getByRole('searchbox',{name:'搜索模型'}).fill('Image 2.5')
    await page.locator('.canvas-model-option-name').first().click()
    assert.ok(!await toggle.evaluate(b=>b.classList.contains('has-disabled-model')))
    assert.deepEqual(errors,[])
  } finally {await context.close()}
}
async function dispatch(browser, kind) {
  const isVideo = kind === 'video' || kind === 'video540'
  const doc=graph(1,false,isVideo ? 'video' : 'image')
  const node=doc.nodes[0]
  const original='/api/upload/content/12'
  const text=model('nano-banana-3-text-to-image','image',image.capabilities)
  const edit=model('nano-banana-3-image-edit','image',{...image.capabilities,modes:['image_edit'],max_reference_images:4})
  const video=model('vidu-q3-pro-t2v','video',{modes:['text_to_video'],resolutions:['540p','720p'],durations:[5],ratios:['16:9'],parameters:['resolution','ratio','duration']})
  if(isVideo) {
    Object.assign(node.config,{model:video.code,resolution:'720p',duration:5,ratio:'16:9',generation_mode:'text_to_video'})
  } else {
    node.config.model='Nano Banana 3'
    if(kind==='edit'){
      node.inputs.reference_images=[original]
      node.config.imageEditMode='edit'
    }
  }
  const {page,context,runs,errors,calls}=await fixture(browser,doc,[text,edit,video])
  try {
    await page.locator('[data-node-id="n0"]').click()
    const submissions = []
    if (kind === 'video540') {
      await page.getByRole('button', { name: '参数设置' }).click()
      const row = page.locator('.canvas-video-setting-row').filter({ hasText: '画质' })
      await row.getByRole('button', { name: '540P' }).click()
      assert.equal(await row.locator('.is-active').innerText(), '540P')
      await page.getByRole('button', { name: '关闭视频参数' }).click()
    }
    page.on('request', request => {
      if (new URL(request.url()).pathname.endsWith('/run-node')) submissions.push(request)
    })
    const start=page.getByRole('button',{name:'开始生成',exact:true})
    await start.click({timeout:6500})
    await page.locator('[data-node-id="n0"].is-running').waitFor({timeout:6000})
    await page.waitForTimeout(300)
    assert.equal(runs.length,1)
    assert.equal(submissions.length, 1)
    assert.equal(submissions[0].method(), 'POST')
    assert.match(submissions[0].headers()['idempotency-key'], /^[a-zA-Z0-9][a-zA-Z0-9._:-]{7,127}$/)
    const payload=runs[0]
    assert.equal(payload.node_id,'n0')
    const inputs=payload.nodes.find(n=>n.id===payload.node_id).inputs
    assert.equal(inputs.model,(isVideo ? video : ({text,edit})[kind]).code)
    if(kind==='edit') assert.deepEqual(inputs.reference_images,[original])
    if(isVideo) assert.equal(inputs.resolution, kind === 'video540' ? '540p' : '720p')
    if(!legacy) assert.equal(payload.expected_quote,56)
    else assert.ok(!('expected_quote' in payload))
    // Optional export for local validation against the matching server schema.
    if (process.env.CANVAS_TEST_PAYLOADS) {
      const name = (legacy ? 'combined' : 'dev') + '-' + kind + '.json'
      const target = require('node:path').join(process.env.CANVAS_TEST_PAYLOADS, name)
      require('node:fs').writeFileSync(target, JSON.stringify(payload))
    }
    assert.ok(calls.includes(legacy?'/api/canvas/workflows/run-node':'/api/canvas/run-node'))
    assert.deepEqual(errors,[])
    console.log('PASS',kind,'single dispatch')
  } finally {await context.close()}
}
;(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.CHROME_EXECUTABLE})
  try {
    await measure(browser)
    await missingMode(browser)
    if (!baseline) for (const kind of ['text','edit','video','video540']) await dispatch(browser,kind)
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
