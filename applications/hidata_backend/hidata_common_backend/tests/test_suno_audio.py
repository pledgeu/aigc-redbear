"""Suno job, billing and backward-compatibility contracts. No paid calls."""
from copy import deepcopy
from types import SimpleNamespace
from decimal import Decimal

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.shared.providers import token6688_audio as api
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import provider_family, advance_provider_job, ProviderSubmissionUnknown
from applications.hidata_aiend.src.factory.audio_factory import AudioFactory
from applications.hidata_aiend.src.schema.audio_schema import AudioGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def offline_policy(monkeypatch):
    monkeypatch.setenv('TOKEN6688_AUDIO_API_KEY', 'audio-test-key')
    monkeypatch.setenv('TOKEN6688_ENDPOINT', 'https://wxs.token6688.com')
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *a: None)


def estimate():
    return {'effective_total_rmb':0.497, 'max_effective_total_rmb':0.497, 'required_freeze_rmb':0.5614,
            'channels':[{'lane':api.LANE}]}


def completed(count=2):
    return {'id':'paid-1', 'status':'completed', 'is_final':True, 'channel_id':api.LANE,
            'duration_seconds':63, 'output_url':'https://example.com/first.mp3',
            'result':{'audios':[{'url':f'https://example.com/{i}.mp3','source_id':f'source-{i}'} for i in range(count)]},
            'billing':{'actual_cost_credits':0.471118, 'actual_cost_micro_usd':65433, 'credits_per_usd':7.2}}


def resolved():
    return AudioFactory().get_model('token6688_audio/suno-music')


def test_checkpoint_and_two_tracks_with_exact_account_cost(monkeypatch):
    calls=[]
    replies=[estimate(), {'credits':{'per_usd':7.2}}, {'task_id':'paid-1','status':'pending'},
             {'id':'paid-1','status':'needs_review','is_final':False}, completed()]
    def transport(method,url,**kw):
        calls.append((method,url,kw))
        assert kw['headers']['Authorization']=='Bearer audio-test-key'
        return httpx.Response(200,json=replies.pop(0))
    monkeypatch.setattr(httpx,'request',transport)
    h,c=resolved()
    job=h.submit_job(AudioGenerateRequest(model=api.MODEL,text='原创钢琴歌曲',client_request_id='stable-request'),c)
    assert job.state=='submitted' and job.provider_task_id=='paid-1'
    body=calls[2][2]['json']
    assert body['lane_id']==api.LANE and body['client_request_id']=='stable-request'
    assert body['params']==calls[0][2]['json']['params']
    job=h.poll_job(job.provider_task_id,job.provider_state,c)
    assert job.state=='processing'
    job=h.poll_job(job.provider_task_id,job.provider_state,c)
    assert len(job.result['audios'])==2
    assert job.result['usage']=={'output_count':2,'generation_calls':1,'provider_cost_cny':'0.471118'}
    assert job.result['audios'][1]['source_id']=='source-1'
    assert sum('/invoke' in url for _,url,_ in calls)==1


@pytest.mark.parametrize('count,points',[(None,120),(0,120),(1,120),(2,120),(3,120)])
def test_fixed_job_price_independent_of_track_count(monkeypatch,count,points):
    monkeypatch.setattr(httpx,'request',lambda *a,**kw:httpx.Response(200,json=estimate()))
    q=PricingService.calculate_quote(api.pricing(),{},[],'P',model_code=api.MODEL,model_type='audio')
    assert q.point==120
    assert q.provider_cost_cny==Decimal('0.5614')
    monkeypatch.setattr(PricingService,'_load_global_policy',lambda:pytest.fail('Use saved price policy'))
    s=PricingService.calculate_settlement(q.pricing_snapshot,{'output_count':count,'usage':{'output_count':count,'provider_cost_cny':'0.471118'}})
    assert s.point==points and s.provider_cost_cny==Decimal('0.471118')


@pytest.mark.parametrize('body',[{'provider_options':{'operation':'stems'}},{'provider_options':{'count':2}},
 {'reference_audio':'https://example.com/a.mp3'},{'music_mode':'bad'},{'lyrics':'x','music_mode':'instrumental'},{'text':'x'*5001}])
def test_invalid_or_extra_paid_operations_never_submit(monkeypatch,body):
    monkeypatch.setattr(httpx,'request',lambda *a,**kw:pytest.fail('Must reject before paid operation'))
    with pytest.raises((api.Token6688Error,ValueError)):
        api.build_params({'text':'P',**body})


@pytest.mark.parametrize('override',[{'required_freeze_rmb':0.9},{'required_freeze_rmb':0.4},{'effective_total_rmb':'NaN'},
 {'max_effective_total_rmb':None},{'channels':[{'lane':'music@OTHER:default'}]}])
def test_price_guard_fails_closed(monkeypatch,override):
    paths=[]
    def transport(method,url,**kw):
        paths.append(url);return httpx.Response(200,json={**estimate(),**override})
    monkeypatch.setattr(httpx,'request',transport)
    h,c=resolved()
    with pytest.raises(BusinessException):h.submit_job(AudioGenerateRequest(model=api.MODEL,text='P'),c)
    assert len(paths)==1 and paths[0].endswith('/pricing-estimate')


@pytest.mark.parametrize('mutate',[lambda t:t.update(id='other'),lambda t:t.update(cdn_pending=True),
 lambda t:t.update(billing={}),lambda t:t.update(result={'audios':[{'url':'ftp://bad/a.mp3'}]}),
 lambda t:t.update(channel_id='music@OTHER:default')])
def test_incomplete_delivery_or_receipt_keeps_accepted_task_pollable(monkeypatch,mutate):
    t=completed();mutate(t)
    monkeypatch.setattr(httpx,'request',lambda *a,**kw:httpx.Response(200,json=t))
    h,c=resolved()
    with pytest.raises(BusinessException) as err:h.poll_job('paid-1',{'supplier_per_usd':'7.2','lane':api.LANE},c)
    assert err.value.status_code==502


def test_supplier_final_failure_is_terminal(monkeypatch):
    monkeypatch.setattr(httpx,'request',lambda *a,**kw:httpx.Response(200,json={'id':'paid-1','status':'failed','is_final':True,'error':'unavailable'}))
    with pytest.raises(BusinessException) as err:resolved()[0].poll_job('paid-1',{},resolved()[1])
    assert err.value.status_code==422


def test_uncertain_submit_not_repeated(monkeypatch):
    calls=[]
    def transport(method,url,**kw):
        calls.append(url)
        if url.endswith('/pricing-estimate'):return httpx.Response(200,json=estimate())
        if url.endswith('/balance'):return httpx.Response(200,json={'credits':{'per_usd':7.2}})
        raise httpx.ReadTimeout('response lost')
    monkeypatch.setattr(httpx,'request',transport)
    h,c=resolved()
    with pytest.raises(BusinessException) as err:h.submit_job(AudioGenerateRequest(model=api.MODEL,text='P'),c)
    assert err.value.status_code==424 and err.value.provider_error['submission_uncertain']
    assert len(calls)==3
    with pytest.raises(ProviderSubmissionUnknown):
        advance_provider_job(family='audio',model=c.model_ref,payload={},saved={'phase':'unknown'},
            call=lambda *a:pytest.fail('Do not resubmit'),persist=lambda *a,**kw:None)


def test_old_audio_routes_and_suno_payload():
    assert provider_family('text_to_audio','huoshanfangzhou') is None
    assert provider_family('text_to_audio',api.PROVIDER)=='audio'
    task=SimpleNamespace(model=SimpleNamespace(code=api.MODEL,provider=SimpleNamespace(code=api.PROVIDER)),
        task_type='text_to_audio',prompt='P',task_no='TASK-1',negative_prompt=None,input_files=[],
        params={'speaker':'legacy-speaker','sample_rate':24000,'speed':1,'music_mode':'song','lyrics':'歌词','music_style':'钢琴'})
    payload=build_generation_provider_payload(task)
    assert payload['lyrics']=='歌词' and payload['client_request_id']=='hidata-suno-TASK-1'
    assert 'speaker' not in payload and 'sample_rate' not in payload
    params=api.build_params(AudioGenerateRequest.model_validate(payload).model_dump())
    assert params['lyrics']=='歌词' and params['style']=='钢琴'


def test_internal_audio_job_endpoint_preserves_auth(monkeypatch):
    from applications.hidata_aiend.src.controller.provider_job_controller import ProviderJobRequest,run_provider_job
    monkeypatch.setenv('AIEND_INTERNAL_SERVICE_SECRET','internal-test')
    req=ProviderJobRequest(family='audio',model='token6688_audio/suno-music',action='submit',payload={'text':'P'})
    with pytest.raises(BusinessException) as err:run_provider_job(req,x_service_secret='wrong')
    assert err.value.status_code==403


def test_audio_persistence_saves_both_ordered_tracks(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    calls=[]
    def save(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(id=len(calls))
    monkeypatch.setattr(GenerateService,'_create_file_output',save)
    files=[]
    summary=GenerateService._save_aiend_outputs(SimpleNamespace(task_type='text_to_audio',params={}),
        {'audios':completed()['result']['audios'],'usage':{'provider_cost_cny':'0.471118'}},files)
    assert len(files)==summary['output_count']==2
    assert [x['sort_order'] for x in calls]==[0,1]
    assert len({x['source_url'] for x in calls})==2
    assert summary['usage']['provider_cost_cny']=='0.471118'


def test_internal_audio_job_success_is_serializable(monkeypatch):
    from applications.hidata_aiend.src.controller.provider_job_controller import ProviderJobRequest,run_provider_job
    monkeypatch.setenv('AIEND_INTERNAL_SERVICE_SECRET','internal-test')
    monkeypatch.setattr(httpx,'request',lambda *a,**kw:httpx.Response(200,json=completed()))
    result=run_provider_job(ProviderJobRequest(family='audio',model='token6688_audio/suno-music',
        action='poll',provider_task_id='paid-1',provider_state={'lane':api.LANE}),x_service_secret='internal-test')
    data=result.model_dump(mode='json')['data']
    assert data['state']=='completed'
    assert len(data['result']['audios'])==2
