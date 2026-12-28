// Run both frontends in integration mode; every API and external navigation is intercepted.
const assert = require('node:assert/strict')
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright')
const common = process.env.COMMON_TEST_URL || 'http://127.0.0.1:5299'
const admin = process.env.ADMIN_TEST_URL || 'http://127.0.0.1:5300'
const returnOrigin = process.env.ADMIN_RETURN_ORIGIN || 'http://127.0.0.1:5177'
const user = { id: 4, account: 'admin-demo', username: '管理员', role: 'admin', status: 1 }

;(async () => {
  const browser = await chromium.launch({ headless: true, ...(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {}) })
  try {
    async function context(status = 200, alreadySignedIn = false) {
      const ctx = await browser.newContext()
      let signedIn = alreadySignedIn
      await ctx.route('**/*', async route => {
        const url = new URL(route.request().url())
        if (![new URL(common).origin, new URL(admin).origin].includes(url.origin)) {
          return route.fulfill({ contentType: 'text/html', body: '<h1>Returned to application</h1>' })
        }
        if (!url.pathname.startsWith('/api/')) return route.continue()
        if (url.pathname === '/api/admin/users') return route.fulfill({ status, json: status === 200
          ? { success: true, data: { items: [], total: 0 } }
          : { success: false, message: '需要完成管理员二次验证' } })
        if (url.pathname === '/api/auth/login' || url.pathname === '/api/auth/phone/login') {
          signedIn = true
          return route.fulfill({ json: { code: 200, success: true, data: { authenticated: true, mfa_required: true, user } } })
        }
        if (url.pathname === '/api/auth/me' && !signedIn && url.origin === new URL(common).origin) return route.fulfill({ status: 401, json: { code: 401 } })
        if (url.pathname === '/api/auth/refresh') return route.fulfill({ status: 401, json: { code: 401 } })
        if (url.pathname === '/api/auth/me') return route.fulfill({ json: { code: 200, success: true, data: { user } } })
        return route.fulfill({ json: { code: 200, success: true, data: { enabled: true } } })
      })
      return ctx
    }
    const ctx = await context()
    const page = await ctx.newPage()
    page.setDefaultTimeout(10000)
    await page.goto(`${common}/login?reason=mfa&redirect=${encodeURIComponent(returnOrigin + '/users')}`)
    await page.locator('#login-title').waitFor()
    assert.equal(await page.locator('[name="admin-secondary-password"]').count(), 0, 'Legacy reason=mfa must not render the four-digit challenge')
    await page.getByRole('button', { name: '账号登录', exact: true }).click()
    await page.locator('[name="account"]').fill('admin-demo')
    await page.locator('[name="password"]').fill('local-test-password')
    await page.locator('button[type="submit"]').first().click()
    await page.waitForURL(returnOrigin + '/users')
    console.log('PASS legacy bookmark and password login with stale mfa_required response')
    await ctx.close()

    const phoneContext = await context()
    const phonePage = await phoneContext.newPage()
    await phonePage.goto(`${common}/login?redirect=${encodeURIComponent(returnOrigin + '/users')}`)
    await phonePage.getByRole('button', { name: '手机号登录', exact: true }).click()
    await phonePage.locator('[name="phone"]').fill('13800000001')
    await phonePage.locator('[name="sms-code"]').fill('123456')
    await phonePage.locator('button[type="submit"]').first().click()
    await phonePage.waitForURL(returnOrigin + '/users')
    console.log('PASS SMS login with stale mfa_required response')
    await phoneContext.close()

    const existingSession = await context(200, true)
    const existingPage = await existingSession.newPage()
    existingPage.setDefaultTimeout(10000)
    await existingPage.goto(`${common}/login?reason=mfa&redirect=${encodeURIComponent(returnOrigin + '/users')}`)
    await existingPage.waitForURL(returnOrigin + '/users')
    console.log('PASS existing session and old bookmark return directly to administration')
    await existingSession.close()

    const denied = await context(403, true)
    const deniedPage = await denied.newPage()
    await deniedPage.goto(admin + '/users')
    await deniedPage.getByText('无权访问管理后台', { exact: true }).waitFor()
    assert.equal(deniedPage.url(), admin + '/users', 'A non-admin must see denial without a login loop')
    console.log('PASS non-admin sessions remain forbidden without a redirect loop')
    await denied.close()

    const limits = await context()
    let attempts = 0
    await limits.route('**/api/auth/login', route => {
      attempts++
      return route.fulfill({ status: attempts === 1 ? 429 : 403, headers: { 'Retry-After': '2' },
        json: { success: false, code: attempts === 1 ? 42910 : 40310, message: attempts === 1 ? '请等待后重试' : '请联系管理员解锁' } })
    })
    const limitedPage = await limits.newPage()
    await limitedPage.goto(common + '/login')
    await limitedPage.locator('[name="account"]').fill('qa-account')
    await limitedPage.locator('#login-password').fill('wrong')
    await limitedPage.locator('button.login-submit').first().click()
    await limitedPage.waitForFunction(() => document.querySelector('#login-password')?.disabled && !document.body.innerText.includes('验证中…'))
    assert.equal(await limitedPage.locator('button.login-submit').first().isDisabled(), true)
    await limitedPage.waitForFunction(() => !document.querySelector('#login-password')?.disabled)
    await limitedPage.locator('#login-password').fill('wrong-again')
    await limitedPage.locator('button.login-submit').first().click()
    await limitedPage.waitForFunction(() => document.body.innerText.includes('联系管理员解锁'))
    assert.equal(await limitedPage.locator('#login-password').isDisabled(), true)
    console.log('PASS cooldown, disabled password controls and permanent lock remain enforced')
    await limits.close()

    const oldBackend = await context(428)
    const adminPage = await oldBackend.newPage()
    await adminPage.goto(admin + '/users')
    await adminPage.getByText('管理后台认证配置尚未更新，请联系管理员。', { exact: true }).waitFor()
    assert.equal(adminPage.url(), admin + '/users', 'A stale 428 must not redirect to the retired challenge')
    console.log('PASS stale backend 428 fails visibly without redirecting to the retired login')
    await oldBackend.close()
  } finally { await browser.close() }
})().catch(error => { console.error(error.message); process.exitCode = 1 })
