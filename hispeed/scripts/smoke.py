"""Check the running standalone instance without paid model requests."""
from pathlib import Path
import sys
import httpx
from dotenv import dotenv_values
ROOT=Path(__file__).resolve().parents[1]
config=dotenv_values(ROOT/'.env')
base=sys.argv[1] if len(sys.argv)>1 else 'http://127.0.0.1:18573'
with httpx.Client(base_url=base,timeout=30,trust_env=False) as client:
    def call(method,path,body=None):
        response=client.request(method,path,json=body,headers={'X-CSRF-Token':client.cookies.get(config.get('HISPEED_COOKIE_PREFIX', '') + 'csrf_token','')})
        if response.status_code>=400:
            # Never print credentials or complete response payloads.
            raise RuntimeError(f'{method} {path}: HTTP {response.status_code}: {response.text[:160]}')
        data=response.json()
        return data.get('data',data)
    session=call('POST','/api/auth/login',{'account':config['HISPEED_ADMIN_ACCOUNT'],'password':config['HISPEED_ADMIN_PASSWORD']})
    assert session['user']['account']==config['HISPEED_ADMIN_ACCOUNT'];print('PASS login with database session')
    call('GET','/api/auth/me');call('GET','/api/developers/entitlement')
    apps=call('GET','/api/developers/applications')['items'];assert apps
    models=call('GET','/api/developers/models')['items'];print('PASS console, applications and models:',len(models))
    app=apps[0]['id'];path=f'/api/developers/applications/{app}/keys'
    key=call('POST',path,{'name':'standalone-smoke','spend_limit_cny':'0.01'})
    try:
        with httpx.Client(base_url=base,timeout=30,trust_env=False,headers={'Authorization':'Bearer '+key['secret']}) as api:
            assert api.get('/api/open/v1/models').status_code==200
            assert api.get('/api/open/v1/generations/not-a-real-task').status_code==404
        assert httpx.get(base+'/api/open/v1/models',trust_env=False).status_code==401
        call('PATCH',path+'/'+key['id'],{'name':'standalone-smoke-edited','spend_limit_cny':'0.02'})
        print('PASS key creation, budget edit, Bearer authentication and anonymous rejection')
    finally:
        call('POST',path+'/'+key['id']+'/revoke',{})
    admin_base='http://127.0.0.1:18577' if base.endswith(':18573') else base
    for path in ['/api/admin/auth/me','/api/admin/open-platform/operations']:
        response=client.get(admin_base+path)
        assert response.status_code==200,(path,response.status_code,response.text[:100])
    print('PASS admin access and supplier operations')
    call('POST','/api/auth/logout',{})
    print('PASS logout; temporary key revoked')
