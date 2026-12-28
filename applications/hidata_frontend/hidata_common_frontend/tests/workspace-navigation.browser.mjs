/** Run against production previews; API fixtures isolate layout from user data. */
import assert from 'node:assert/strict'
import { mkdir, writeFile } from 'node:fs/promises'
const { chromium } = await import(process.env.HIDATA_PLAYWRIGHT_MODULE || 'playwright')
const common = process.env.HIDATA_COMMON_PREVIEW || 'http://127.0.0.1:5973'
const artifacts = process.env.HIDATA_BROWSER_ARTIFACTS
const browser = await chromium.launch({ channel: 'chrome', headless: true })
const cases = []
const errors = []
try {
  if (artifacts) await mkdir(artifacts, { recursive: true })
  for (const account of ['navigation-qa', 'admin-demo']) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    page.on('pageerror', error => errors.push(error.message))
    const user = { id: 987654321, account, username: '导航验收', role: 'user', status: 1 }
    await page.addInitScript(user => {
      localStorage.setItem('user', JSON.stringify(user))
      localStorage.setItem('hidata:launch:gif-sticker-v2:' + user.id, '1')
    }, user)
    const sharedGalleryRequests = []
    await page.route('**/api/**', route => {
      const path = new URL(route.request().url()).pathname
      if (!path.startsWith('/api/')) return route.continue()
      if (path === '/api/showcase/materials') sharedGalleryRequests.push(path)
      let data = []
      if (path === '/api/auth/me') data = user
      if (path === '/api/channel/me') data = { companies: [] }
      if (path.includes('points')) data = { balance: 12345678 }
      return route.fulfill({ json: { code: 200, success: true, data } })
    })
    for (const [base, path, prefix] of [[common, '/', 'creator'], [common, '/projects', 'unified']]) {
      await page.goto(base + path)
      await page.locator(prefix === 'creator' ? '.creator-header' : '.unified-nav').waitFor()
      if (prefix === 'creator') await page.locator('.creator-nav button').last().waitFor()
      else await page.locator('.unified-nav__profile').waitFor()
      await page.evaluate(() => document.fonts.ready)
      for (const width of [2560, 2200, 1920, 1801, 1800, 1660, 1650, 1440, 1361, 1280, 1024, 800, 720, 390, 320]) {
        await page.setViewportSize({ width, height: 900 })
        await page.waitForTimeout(150)
        const result = await page.evaluate(prefix => {
          const rect = selector => {
            const value = document.querySelector(selector).getBoundingClientRect()
            return { x: value.x, y: value.y, right: value.right, bottom: value.bottom, width: value.width, height: value.height }
          }
          const nav = rect(prefix === 'creator' ? '.creator-nav' : '.unified-nav__links')
          const account = rect(prefix === 'creator' ? '.creator-account' : '.unified-nav__account')
          const language = prefix === 'creator' ? rect('.creator-language-nav') : null
          const sameRow = (a, b) => a.y < b.bottom && a.bottom > b.y
          return {
            offCenter: prefix === 'creator' && innerWidth >= 800 && Math.abs((nav.x + nav.right) / 2 - innerWidth / 2) > 2,
            overlap: nav.width > 0 && ((sameRow(nav, account) && nav.right > account.x + 1) || (language && sameRow(nav, language) && language.right > nav.x + 1)),
            overflow: account.right > innerWidth + 1 || nav.x < -1,
            desktopWrapped: prefix === 'creator' && innerWidth >= 1024 &&
              Math.max(...[nav, account].map(r => r.y + r.height / 2)) - Math.min(...[nav, account].map(r => r.y + r.height / 2)) > 8,
          }
        }, prefix)
        cases.push({ account, path, width, ...result })
      }
      await page.setViewportSize({ width: 1440, height: 900 })
      await page.getByRole('button', { name: '打开账号菜单', exact: true }).click()
      await page.getByRole('menu', { name: '账号菜单' }).waitFor()
      await page.getByRole('button', { name: '打开账号菜单', exact: true }).click()
      if (prefix === 'creator') {
        assert.equal(await page.locator('#shared-materials').count(), 0)
        assert.deepEqual(sharedGalleryRequests, [])
        await page.locator('#materials').waitFor({ state: 'attached' })
        await page.locator('.hidata-language-switcher__trigger').click()
        await page.locator('.hidata-language-switcher__panel').waitFor()
        await page.keyboard.press('Escape')
      } else {
        await page.setViewportSize({ width: 320, height: 900 })
        await page.getByRole('button', { name: '打开工作区导航' }).click()
        await page.getByRole('navigation', { name: '移动端工作区导航' }).waitFor()
        assert.ok(await page.locator('.unified-nav__mobile a[href*="/canvas"]').count())
        await page.getByRole('button', { name: '打开工作区导航' }).click()
      }
      if (artifacts) {
        await page.setViewportSize({ width: 1440, height: 900 })
        await page.screenshot({ path: `${artifacts}/${prefix}-${account}.png` })
      }
    }
    await page.close()
  }
  const failures = cases.filter(result => result.offCenter || result.overlap || result.overflow || result.desktopWrapped)
  if (artifacts) await writeFile(`${artifacts}/navigation.json`, JSON.stringify({ cases, errors }, null, 2))
  assert.deepEqual(failures, [])
  assert.deepEqual(errors, [])
  console.log(JSON.stringify({ cases: cases.length, failures: 0, pageErrors: errors.length,
    scope: 'Production previews with isolated API fixtures; not live authentication or generation' }))
} finally {
  await browser.close()
}
