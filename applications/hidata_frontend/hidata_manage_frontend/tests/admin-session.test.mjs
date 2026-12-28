import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { compileScript, parse } from '@vue/compiler-sfc'
import * as envSdk from '@hidata/frontend-sdk/environment'
import { setActiveLogger } from '@hidata/frontend-sdk/logger'
import { workspaceOrigin } from '@hidata/frontend-sdk/workspace-navigation'
import { createAdminSession } from '../src/services/adminSession.ts'
import ts from 'typescript'
import * as vue from 'vue'

const records = []
const record = (...args) => records.push(args)
setActiveLogger({ info: record, warn: record, error: record })

const read = path => readFileSync(new URL('../src/' + path, import.meta.url), 'utf8')
const app = compileScript(parse(read('App.vue')).descriptor, { id: 'admin-login' }).content
const json = (status, data) => Response.json({ success: status === 200, data }, { status })
const profile = { id: 17, role: 'admin', account: 'operator' }

// Use real Vue setup, session SDK and admin response unwrapping with isolated HTTP fixtures.
function load(source, modules, window) {
  const code = ts.transpileModule(source, {
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
  }).outputText
  const result = {}
  new Function('require', 'exports', 'window', code)(name => {
    assert.ok(name in modules, name)
    return modules[name]
  }, result, window)
  return result
}

function setup(local = true, mock = false) {
  const redirects = []
  const env = {
    DEV: mock, MODE: mock ? 'development' : 'production', VITE_MOCK_ENABLED: String(mock),
    VITE_ADMIN_LOCAL_LOGIN: String(local), VITE_MAIN_APP_ORIGIN: 'https://creator.example',
  }
  const location = { href: 'https://admin.example/ai/models?q=video#list', replace: url => redirects.push(url) }
  const service = load(read('services/adminAuth.ts').replaceAll('import.meta.env', JSON.stringify(env)), {
    '@hidata/frontend-sdk/workspace-navigation': { workspaceOrigin: key => workspaceOrigin(key, env, location) },
    '@hidata/frontend-sdk/environment': envSdk,
    './adminSession': { createAdminSession },
    '../features/finance/mocks/finance-mock': { mockFinanceFetch: () => json(200, profile) },
  }, { location })
  const api = load(read('api/admin.ts'), {
    '@hidata/frontend-sdk/model-display': {}, '../services/adminAuth': service, '../composables/useAdminList': {},
  })
  let mount
  const component = load(app, {
    vue: { ...vue, provide() {}, onMounted: fn => { mount = fn } },
    './api/admin': api, './services/adminAuth': service, './layout/AdminLayout.vue': {},
  })
  const state = component.default.setup({}, { expose() {} })
  return { state, service, mount, redirects, location }
}

test('local mode preserves deep links, verifies the admin role and logs out with CSRF', async t => {
  const { state, mount, redirects, location } = setup()
  const steps = [
    ['/api/admin/auth/me', 401], ['/api/auth/refresh', 401],
    ['/api/auth/login', 200, { authenticated: true }], ['/api/admin/auth/me', 403],
    ['/api/auth/logout', 200],
    ['/api/auth/login', 200, { authenticated: true }], ['/api/admin/auth/me', 200, profile],
    ['/api/auth/logout', 200],
  ]
  globalThis.document = { cookie: '' }
  t.after(() => { delete globalThis.document })
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    const [path, status, data] = steps.shift()
    assert.equal(url, path)
    assert.equal(init.credentials, 'include')
    if (url === '/api/auth/login') {
      assert.equal(init.method, 'POST')
      assert.deepEqual(JSON.parse(init.body), { account: 'operator', password: ' fixture ' })
      document.cookie = 'csrf_token=current'
    } else if (url === '/api/auth/logout') {
      assert.equal(init.method, 'POST')
      assert.equal(init.headers.get('X-CSRF-Token'), 'current')
      document.cookie = ''
    }
    return json(status, data)
  })
  await mount()
  assert.equal(state.phase.value, 'login')
  for (const authorized of [false, true]) {
    state.account.value = 'operator'
    state.password.value = { value: ' fixture ', focus() {} }
    await state.login()
    assert.equal(state.password.value.value, '')
    assert.deepEqual(state.admin.value, authorized ? profile : null)
    if (!authorized) assert.equal(state.phase.value, 'forbidden')
    await state.logout()
    assert.equal(state.phase.value, 'login')
    assert.equal(state.admin.value, null)
  }
  assert.equal(location.href, 'https://admin.example/ai/models?q=video#list')
  assert.deepEqual(steps, [])
  assert.deepEqual(redirects, [])
})

test('invalid credentials do not refresh or echo response contents', async t => {
  const session = createAdminSession(() => assert.fail('login should not redirect'))
  const calls = t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ success: false, message: 'private-input' }, { status: 401 }))
  await assert.rejects(session.login('operator', 'private-input'), { message: '登录失败，请检查账号和密码' })
  assert.equal(calls.mock.callCount(), 1)
  assert.doesNotMatch(JSON.stringify(records), /private-input|fixture/)
})

test('successful refresh replays once, failed logout keeps the session visible for retry', async t => {
  const responses = [json(401), json(200), json(200, profile), json(503)]
  const session = createAdminSession(() => assert.fail('unexpected redirect'))
  t.mock.method(globalThis, 'fetch', async () => responses.shift())
  assert.equal((await session.request('/api/admin/auth/me')).status, 200)
  await assert.rejects(session.logout(), /退出失败/)
  assert.deepEqual(responses, [])
})

test('legacy mode returns via the main origin and development mocks stay offline', async t => {
  const calls = t.mock.method(globalThis, 'fetch', async () => json(401))
  const legacy = setup(false)
  await legacy.mount()
  const url = new URL(legacy.redirects[0])
  assert.equal(url.origin + url.pathname, 'https://creator.example/login')
  assert.equal(url.searchParams.get('redirect'), legacy.location.href)
  const mock = setup(true, true)
  await mock.mount()
  assert.deepEqual(mock.state.admin.value, profile)
  assert.equal(mock.service.localAdminLogin, false)
  assert.equal(calls.mock.callCount(), 2)
})
