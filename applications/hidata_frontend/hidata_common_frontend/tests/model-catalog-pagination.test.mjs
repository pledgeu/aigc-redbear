import assert from 'node:assert/strict'
import test from 'node:test'
import { registerHooks } from 'node:module'

const auth = 'data:text/javascript,' + encodeURIComponent('export const authFetch = url => globalThis.catalogPageFetch(url)')
const hooks = registerHooks({
 resolve(specifier, context, nextResolve) {
  if (specifier === './auth' && context.parentURL?.endsWith('/shared/api/models.ts')) {
   return { url: auth, shortCircuit: true }
  }
  return nextResolve(specifier, context)
 }
})
test.after(() => { hooks.deregister(); delete globalThis.catalogPageFetch })
const { fetchEnabledModels } = await import('../src/shared/api/models.ts')
const firstPage = Array.from({ length: 100 }, (_, index) => ({ code: `existing-${index}` }))

test('Common loads the entire model catalog beyond the first hundred entries', async () => {
 globalThis.catalogPageFetch = async url => ({ ok: true, json: async () => url.includes('pricing-policy')
  ? { data: { version: 1 } }
  : { total: 101, items: url.includes('offset=100') ? [{ code: 'token6688-stable-seedance-2-0' }] : firstPage }
 })
 const models = await fetchEnabledModels()
 assert.equal(models.length, 101)
 assert.equal(models[100].code, 'token6688-stable-seedance-2-0')
})

test('Common does not accept an unexpectedly empty later model page', async () => {
 globalThis.catalogPageFetch = async url => ({ ok: true, json: async () => url.includes('pricing-policy')
  ? { data: { version: 1 } }
  : { total: 101, items: url.includes('offset=100') ? [] : firstPage }
 })
 await assert.rejects(fetchEnabledModels(), /模型目录加载不完整/)
})
