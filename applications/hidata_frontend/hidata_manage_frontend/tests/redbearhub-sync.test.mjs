import assert from 'node:assert/strict'
import { registerHooks } from 'node:module'
import test from 'node:test'

const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === '../services/adminAuth') {
      return {
        shortCircuit: true,
        url: 'data:text/javascript,export const adminFetch=(url,init)=>globalThis.adminRequest(url,init)',
      }
    }
    if (specifier === '../composables/useAdminList') {
      return { shortCircuit: true, url: 'data:text/javascript,export const notFoundError=()=>new Error("missing")' }
    }
    return nextResolve(specifier, context)
  },
})
test.after(() => { hooks.deregister(); delete globalThis.adminRequest })
const { syncRedBearHubModels, saveModulePricing } = await import('../src/api/admin.ts')

test('manual catalog sync posts through the authenticated admin API without a browser key', async () => {
  globalThis.adminRequest = async (url, init) => {
    assert.equal(url, '/api/admin/aiproviders/redbearhub/sync')
    assert.deepEqual(init, { method: 'POST' })
    return Response.json({ success: true, data: { count: 158 } })
  }
  assert.deepEqual(await syncRedBearHubModels(), { count: 158 })
  globalThis.adminRequest = async () => Response.json({ success: false, message: '请先配置 RedBear Hub 密钥' }, { status: 503 })
  await assert.rejects(syncRedBearHubModels(), /请先配置 RedBear Hub 密钥/)
})

test('RedBear Hub pricing preserves the catalog identity and revision and only sends a multiplier', async () => {
  const input = { revision: 3, sale: { mode: 'multiplier', multiplier: '1.2', unit_price_cny: null }, cost_config: null }
  globalThis.adminRequest = async (url, init) => {
    assert.equal(url, '/api/admin/pricing/canvas/redbearhub-seedance-2-5')
    assert.equal(init.method, 'PUT')
    assert.deepEqual(JSON.parse(init.body), input)
    return Response.json({ success: true, data: { revision: 4 } })
  }
  assert.deepEqual(await saveModulePricing('canvas', 'redbearhub-seedance-2-5', input), { revision: 4 })
})
