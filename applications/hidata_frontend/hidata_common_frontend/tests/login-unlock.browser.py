"""Live Vue page regression with intercepted auth APIs; no real account is locked."""
import os
from playwright.sync_api import sync_playwright, expect

base = os.getenv('COMMON_TEST_URL', 'http://127.0.0.1:5273')
user = dict(id=9, account='unlock-regression', username='测试账号', role='user', status=1)
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv('CHROME_PATH', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'), headless=True)
    for code, status in ((42910, 429), (40310, 403)):
        state = dict(unlocked=False, signed_in=False, attempts=0)
        context = browser.new_context()
        def handle(route):
            path = route.request.url.split('/api/')[-1]
            if path == 'auth/login':
                state['attempts'] += 1
                if not state['unlocked']:
                    route.fulfill(status=status, headers={'Retry-After':'600'}, json={'success':False,'code':code,'message':'密码错误次数过多，请在10分钟后重试'})
                else:
                    state['signed_in']=True
                    route.fulfill(json={'code':200,'success':True,'data':{'authenticated':True,'user':user}})
            elif path == 'auth/me':
                route.fulfill(status=200 if state['signed_in'] else 401, json={'code':200 if state['signed_in'] else 401,'success':state['signed_in'],'data':{'user':user} if state['signed_in'] else None})
            elif path == 'auth/refresh':
                route.fulfill(status=401,json={'success':False,'code':401})
            else:
                route.fulfill(json={'code':200,'success':True,'data':{'enabled':False}})
        context.route(base+'/api/**',handle)
        page=context.new_page()
        page.goto(base+'/login?redirect=/home')
        account=page.locator('input[name=account]'); password=page.locator('#login-password'); submit=page.locator('.login-submit').first
        account.fill(user['account']);password.fill('test-only-invalid-password');submit.click()
        expect(page.get_by_text('密码错误次数过多，请在10分钟后重试',exact=True)).to_be_visible()
        expect(password).to_be_enabled(timeout=1500)
        expect(submit).to_be_enabled(timeout=1500)
        # Rechecks before the administrator resets must still reach server rejection.
        password.fill('test-only-correct-password');submit.click()
        expect(page.get_by_text('密码错误次数过多，请在10分钟后重试',exact=True)).to_be_visible()
        assert state['attempts']==2 and not state['signed_in']
        # Same page, no refresh and no waiting for the original 600s timer.
        state['unlocked']=True
        password.fill('test-only-correct-password');submit.click()
        page.wait_for_url('**/home')
        assert state['attempts']==3 and state['signed_in']
        print(f'PASS {code}: server enforced restriction; administrator unlock allows immediate same-page login')
        context.close()
    browser.close()
