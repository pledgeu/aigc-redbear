"""Run local Vite with VITE_MOCK_ENABLED=false; intercept APIs, never save live config."""
import copy
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[4]
BASE = os.getenv('HIDATA_ADMIN_TEST_URL', 'http://127.0.0.1:15179')
OUT = ROOT / '.dev/preferred-failover-20261202'
OUT.mkdir(parents=True, exist_ok=True)
fixtures = json.loads((ROOT / 'applications/hidata_frontend/hidata_manage_frontend/src/mocks/admin-fixtures.json').read_text())
policy = dict(family_code='image2', display_name='Image2', primary_provider_code='wavespeed', enabled_provider_codes=['wavespeed','azure_openai','apiyi'], configured=True, strategy='priority', cooldown_seconds=60, supported_strategies=['priority','round_robin'], supported_features=['priority_cooldown','ordered_fallback'], routes=[dict(provider_code=p,provider_name=n,model_code=c,model_codes=[c,c.replace('text-to-image','image-edit')],enabled=True,available=True,provider_available=True,model_available=True,priority=i+1,cooldown_seconds_by_mode=[0,0]) for i,(p,n,c) in enumerate([('apiyi','API易','gpt-image-2-text-to-image'),('wavespeed','WaveSpeed','gpt-image-2-text-to-image'),('azure_openai','Azure OpenAI','azure-gpt-image-2-text-to-image')])])
writes=[]; errors=[]; legacy=False; failing=False

def handle(route):
    req=route.request; path=urlsplit(req.url).path
    if path=='/api/admin/model-provider-routes':
        if legacy: route.fulfill(status=404,json={}); return
        data=[policy]
    elif '/model-provider-routes/' in path:
        if path.rsplit('/',1)[-1]!='image2': route.fulfill(status=404,json={}); return
        if req.method=='PUT':
            writes.append(req.post_data_json)
            if failing: route.fulfill(status=500,json={'success':False,'message':'策略保存失败测试'}); return
            policy.update(req.post_data_json)
        data=copy.deepcopy(policy)
        if legacy: data={k:v for k,v in data.items() if k not in {'strategy','cooldown_seconds','supported_strategies','supported_features','configured'}}
    elif path=='/api/admin/aimodels': data={'items':[],'total':0}
    else: data=fixtures.get(path,{'items':[],'total':0})
    route.fulfill(json={'success':True,'data':data})

def chain(page):
    return [next(name for name in ['WaveSpeed','Azure OpenAI','API易'] if name in item) for item in page.locator('.routing-order li').all_text_contents()]

with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',headless=True)
    page=browser.new_page(viewport={'width':1440,'height':1100}); page.set_default_timeout(5000)
    page.on('pageerror',lambda error:errors.append(str(error)))
    page.route(BASE+'/api/**',handle); page.goto(BASE+'/ai/models')
    expect(page.get_by_role('radio',name='首选失败切备用',exact=False)).to_be_checked()
    expect(page.locator('input[type=number]')).to_have_value('60')
    assert chain(page)==['WaveSpeed','Azure OpenAI','API易']
    page.get_by_role('button',name='将 API易 提前',exact=True).click()
    assert chain(page)==['WaveSpeed','API易','Azure OpenAI']
    page.get_by_role('button',name='模型目录',exact=True).click(); page.get_by_role('button',name='供应商路由',exact=True).click()
    assert chain(page)==['WaveSpeed','API易','Azure OpenAI']
    policy['routes'][0]['cooldown_seconds_by_mode']=[20,0]
    page.get_by_role('button',name='刷新状态',exact=True).click()
    expect(page.get_by_text('冷却约 20 秒',exact=False)).to_be_visible()
    assert chain(page)==['WaveSpeed','API易','Azure OpenAI'], 'Refresh replaced unsaved order'
    failing=True; page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('alert')).to_contain_text('策略保存失败测试')
    assert writes[-1]['enabled_provider_codes']==['wavespeed','apiyi','azure_openai']
    assert writes[-1]['primary_provider_code']=='wavespeed' and writes[-1]['strategy']=='priority'
    failing=False; page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    page.get_by_role('radio',name='首选 Azure OpenAI',exact=True).check()
    assert chain(page)==['Azure OpenAI','WaveSpeed','API易']
    page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    assert writes[-1]['enabled_provider_codes']==['azure_openai','wavespeed','apiyi']
    page.get_by_role('checkbox',name='启用 Azure OpenAI',exact=True).uncheck()
    assert chain(page)==['WaveSpeed','API易']
    page.get_by_role('button',name='撤销修改',exact=True).click()
    assert chain(page)==['Azure OpenAI','WaveSpeed','API易']
    page.screenshot(path=str(OUT/'admin-preferred-desktop.png'),full_page=True)
    page.set_viewport_size({'width':390,'height':844})
    page.screenshot(path=str(OUT/'admin-preferred-mobile.png'),full_page=True)
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'Mobile overflow'
    page.get_by_role('button',name='将 API易 提前',exact=True).click()
    assert chain(page)==['Azure OpenAI','API易','WaveSpeed']
    page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    # Priority-only deployments may independently advertise cooldown support.
    policy['supported_strategies']=['priority']
    page.reload()
    expect(page.get_by_role('radio',name='智能轮询',exact=False)).to_be_disabled()
    expect(page.locator('input[type=number]')).to_have_value('60')
    page.locator('input[type=number]').fill('90')
    page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    assert writes[-1].get('strategy')=='priority' and writes[-1].get('cooldown_seconds')==90
    policy['supported_strategies']=['priority','round_robin']
    policy['cooldown_seconds']=60
    # The immediately preceding release supports RR but has no priority cooldown.
    policy.pop('supported_features')
    page.reload()
    expect(page.get_by_role('radio',name='首选失败切备用',exact=False)).to_be_checked()
    expect(page.locator('input[type=number]')).to_have_count(0)
    page.get_by_role('radio',name='智能轮询',exact=False).check()
    expect(page.locator('input[type=number]')).to_have_value('60')
    page.locator('input[type=number]').fill('75')
    page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    assert writes[-1]['strategy']=='round_robin' and writes[-1]['cooldown_seconds']==75
    page.get_by_role('radio',name='首选失败切备用',exact=False).check()
    expect(page.locator('input[type=number]')).to_have_count(0)
    page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    assert writes[-1]['strategy']=='priority' and writes[-1]['cooldown_seconds']==75
    legacy=True; page.reload()
    page.get_by_role('button',name='Hi Image2',exact=False).first.click()
    expect(page.get_by_role('radio',name='智能轮询',exact=False)).to_be_disabled()
    expect(page.locator('input[type=number]')).to_have_count(0)
    page.get_by_role('button',name='将 WaveSpeed 提前',exact=True).click()
    page.get_by_role('button',name='保存路由策略').click()
    expect(page.get_by_role('status')).to_contain_text('策略已保存')
    assert set(writes[-1])=={'enabled_provider_codes','primary_provider_code'}
    assert writes[-1]['enabled_provider_codes']==['azure_openai','wavespeed','apiyi']
    assert not errors,errors
    browser.close()
print(json.dumps({'result':'PASS','writes':len(writes),'final_order':writes[-1]['enabled_provider_codes'],'legacy_payload_fields':list(writes[-1]),'page_errors':errors},ensure_ascii=False))
