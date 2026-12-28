import assert from 'node:assert/strict'
import test from 'node:test'
import fs from 'node:fs'
import vm from 'node:vm'
import ts from 'typescript'
import { workspaceUrl } from '@hidata/frontend-sdk/workspace-navigation'

test('Canvas restores cookie identity before constructing an editor on another origin', async () => {
  const calls = []
  let offline = false
  const site = new URL('https://www.example.com/canvas/new')
  const redirects = []
  const context = vm.createContext({window:{location:{assign:url=>redirects.push(url)}}})
  const exports = {
    vue: {defineComponent: value => value},
    'vue-router': {createWebHistory:()=>({}),createRouter:options=>({options,afterEach(){},onError(){}})},
    '@hidata/frontend-sdk/workspace-navigation': {workspaceUrl: path => workspaceUrl(path, {}, site)},
    '@hidata/frontend-sdk/logger': {getActiveLogger:()=>null,logRouteTransition(){}},
    '@/shared/lib/route-loading': {clearRouteLoading(){},hideRouteLoading(){}},
    '@/shared/config/runtime': {integrationDemoEnabled:false},
    '@/shared/api/auth': {ensureAuthSession:async options=>{ calls.push(options); if(offline) throw new Error('offline'); return {id:1} }},
  }
  const code = ts.transpileModule(fs.readFileSync('src/app/router/index.ts','utf8'),{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}}).outputText
  const module = new vm.SourceTextModule(code,{context})
  await module.link(specifier=>new vm.SyntheticModule(Object.keys(exports[specifier]),function(){
    for(const [key,value] of Object.entries(exports[specifier]))this.setExport(key,value)
  },{context}))
  await module.evaluate()
  const routes = module.namespace.default.options.routes
  for(const path of ['/canvas','/canvas/new','/canvas/:canvasId']) {
    assert.equal(await routes.find(item=>item.path===path).beforeEnter(),true)
    assert.equal(calls.at(-1).verify,true)
  }
  const fallback = routes.find(item => item.path === '/:pathMatch(.*)*')
  assert.equal(fallback.beforeEnter({fullPath:'/projects?tab=recent#latest'}), false)
  assert.deepEqual(redirects, ['https://www.example.com/projects?tab=recent#latest'])
  offline=true
  assert.equal(await routes.find(item=>item.path==='/canvas').beforeEnter(),true,'Offline checks retain local drafting')
})
