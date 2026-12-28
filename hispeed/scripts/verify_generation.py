"""Exercise HTTP -> PostgreSQL -> Redis/Celery -> AIEND -> private media -> billing.

Only run against this package's local disposable instance. Replaces its AIEND
with an offline upstream fixture for the duration, then restores the real entrypoint.
"""
from pathlib import Path
import json,os,signal,subprocess,sys,time,uuid
import httpx
from dotenv import dotenv_values
import hispeed as lifecycle
from runtime import load_environment
ROOT=Path(__file__).resolve().parents[1]
registry=json.loads(lifecycle.REGISTRY.read_text())
assert registry['root']==str(ROOT)
index=next(i for i,e in enumerate(registry['processes']) if e['name']=='aiend')
entry=registry['processes'][index]
assert entry['marker'] in subprocess.check_output(['ps','-p',str(entry['pid']),'-o','command='],text=True)
started=subprocess.check_output(['ps','-p',str(entry['pid']),'-o','lstart='],text=True).strip()
assert started==entry['started']
os.killpg(entry['pid'],signal.SIGTERM)
for _ in range(100):
    if not lifecycle.healthy('http://127.0.0.1:18540/health'):break
    time.sleep(.1)
time.sleep(.5)
config=dotenv_values(ROOT/'.env')

def ai(module):
    command=[sys.executable,'-m','uvicorn',module,'--host','127.0.0.1','--port','18540']
    with (ROOT/'.runtime/logs/generation-verifier.log').open('ab') as log:
        p=subprocess.Popen(command,cwd=ROOT,env=load_environment('aiend'),stdout=log,stderr=log,start_new_session=True)
    registry['processes'][index]={'name':'aiend','pid':p.pid,'marker':' '.join(command[1:]),'started':subprocess.check_output(['ps','-p',str(p.pid),'-o','lstart='],text=True).strip()}
    lifecycle.save(registry)
    lifecycle.wait_http('http://127.0.0.1:18540/health',p)
    return p

process=None
try:
    process=ai('scripts.offline_provider:app')
    base='http://127.0.0.1:18573';admin='http://127.0.0.1:18577'
    with httpx.Client(timeout=30,trust_env=False) as client:
        def call(method,path,body=None,management=False):
            r=client.request(method,(admin if management else base)+path,json=body,headers={'X-CSRF-Token':client.cookies.get(config.get('HISPEED_COOKIE_PREFIX', '') + 'csrf_token','')})
            if r.status_code>=400:raise RuntimeError(f'{method} {path}: {r.status_code}: {r.text[:240]}')
            result=r.json();return result.get('data',result)
        call('POST','/api/auth/login',{'account':config['HISPEED_ADMIN_ACCOUNT'],'password':config['HISPEED_ADMIN_PASSWORD']})
        before=call('GET','/api/billing/points/overview')['balance']
        def adjust(points):
            return call('POST','/api/admin/billing/point-transactions/adjust',{'account':config['HISPEED_ADMIN_ACCOUNT'],'change_amount':points,'reason':'Isolated offline generation verification'},True)
        key=publication=None
        try:
            adjust(100)
            connection=call('POST','/api/admin/open-platform/connections',{'label':'Offline startup verification','base_url':'https://offline-smoke.example.com/v1','upstream_model':'offline-smoke-image','api_key':'offline-fixture'},True)
            name='offline-smoke-'+uuid.uuid4().hex[:10]
            publication=call('POST','/api/admin/open-platform/models',{'public_id':name,'display_name':'Offline startup verification','connection_id':connection['id'],'provider_cost_cny':'0.01','defaults':{'size':'1024x1024'},'parameters':{'size':{'type':'string','enum':['1024x1024']}}},True)
            app=call('GET','/api/developers/applications')['items'][0]['id']
            path=f'/api/developers/applications/{app}/keys'
            key=call('POST',path,{'name':'offline-generation-verification','spend_limit_cny':'0.10'})
            with httpx.Client(base_url=base,headers={'Authorization':'Bearer '+key['secret']},timeout=30,trust_env=False) as api:
                payload={'model':name,'prompt':'offline queue and file verification'}
                quote=api.post('/api/open/v1/quotes',json=payload);assert quote.status_code==200,quote.text[:200]
                token='offline-'+uuid.uuid4().hex
                result=api.post('/api/open/v1/generations',json=payload,headers={'Idempotency-Key':token});assert result.status_code==202,result.text[:240]
                task=result.json();task_id=task['task_id']
                replay=api.post('/api/open/v1/generations',json=payload,headers={'Idempotency-Key':token});assert replay.json()['task_id']==task_id
                for _ in range(120):
                    response=api.get(task['status_url']);assert response.status_code==200,response.text[:200]
                    task=response.json()
                    if task['status'] not in ['queued','running']:break
                    time.sleep(.5)
                assert task['status']=='succeeded',(task['status'],task.get('error'))
                output=task['outputs'][0]
                url=output.get('download_url') or output.get('url')
                assert url, list(output)
                media=api.get(url)
                assert media.status_code==200 and media.content.startswith(b'\x89PNG\r\n\x1a\n')
                wallet=call('GET','/api/billing/points/overview')
                assert wallet['frozen_balance']==0 and wallet['balance']<before+100
                result={'status':'passed','supplier':'offline fixture, no real supplier requests','task_id':task_id,'output_bytes':len(media.content),'charged_points':before+100-wallet['balance'],'idempotent_replay':True,'frozen_balance':wallet['frozen_balance']}
                (ROOT/'.runtime/generation-verification.json').write_text(json.dumps(result,indent=2)+'\n')
                print(json.dumps(result))
        finally:
            if key:call('POST',path+'/'+key['id']+'/revoke',{})
            if publication:call('PATCH','/api/admin/open-platform/models/'+name,{'enabled':False},True)
            remaining=call('GET','/api/billing/points/overview')['balance']
            if remaining!=before:adjust(before-remaining)
            call('POST','/api/auth/logout',{})
finally:
    if process:
        os.killpg(process.pid,signal.SIGTERM)
        process.wait(timeout=15)
    ai('applications.hidata_aiend.src.main:app')
