import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { registerHooks } from 'node:module'
import test from 'node:test'

const hooks = registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier === '../services/adminAuth') {
      return { shortCircuit: true, url: 'data:text/javascript,export const adminFetch=(...args)=>globalThis.adminRequest(...args)' }
    }
    if (specifier === '../composables/useAdminList') {
      return { shortCircuit: true, url: 'data:text/javascript,export const notFoundError=()=>new Error("missing")' }
    }
    return nextResolve(specifier, context)
  },
})
test.after(() => { hooks.deregister(); delete globalThis.adminRequest })
const { fetchAdminIdentity, setAdminAccessHandlers, inviteUser, adjustPoints } = await import('../src/api/admin.ts')

test('the authenticated profile supplies the admin role and refuses ordinary accounts', async () => {
  const profile = { id: 1, username: '管理员', role: 'super_admin', account: 'Ops' }
  globalThis.adminRequest = async (url) => {
    assert.equal(url, '/api/admin/auth/me')
    return Response.json({ success: true, data: profile })
  }
  assert.deepEqual(await fetchAdminIdentity(), profile)
  let denied = false
  setAdminAccessHandlers({ onAccessDenied() { denied = true } })
  globalThis.adminRequest = async () => Response.json({ success: false }, { status: 403 })
  await assert.rejects(fetchAdminIdentity())
  assert.equal(denied, true)
  setAdminAccessHandlers({})
})

test('ordinary account creation and a small point grant use separate authenticated writes', async () => {
  const account = 'abc'
  const registration = { account, temporary_password: randomUUID(), initial_points: 0 }
  const grant = { account, change_amount: 1, reason: '测试' }
  const calls = []
  globalThis.adminRequest = async (url, init) => {
    assert.equal(init.method, 'POST')
    assert.equal(init.headers['Content-Type'], 'application/json')
    calls.push([url, JSON.parse(init.body)])
    return Response.json({ success: true, data: { account, role: 'user' } })
  }
  assert.equal((await inviteUser(registration)).role, 'user')
  await adjustPoints(grant)
  assert.deepEqual(calls, [
    ['/api/admin/users/invite', registration],
    ['/api/admin/billing/point-transactions/adjust', grant],
  ])
})
