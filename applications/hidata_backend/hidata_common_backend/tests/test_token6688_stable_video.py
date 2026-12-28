"""The stable key has its own lanes, exact variants, prices and durable receipts."""
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.shared.providers import token6688_video as v
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException as AiendError
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import provider_family, advance_provider_job, ProviderSubmissionUnknown
from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import task_cost
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException as BackendError

URL='https://example.com/reference.png'
PREFIX='token6688-stable-'


def test_registration_preserves_legacy_json_string_route_policy():
    from scripts.register_token6688_stable_video import policy_value
    assert policy_value('{"enabled_provider_codes":["jinchuan","rayix"],"cooldown_seconds":90}') == {
        'enabled_provider_codes': ['jinchuan', 'rayix'], 'cooldown_seconds': 90}
    with pytest.raises(ValueError):
        policy_value('["jinchuan"]')


def values(code):
    spec=v.STABLE_MODELS[code]
    params={**spec['defaults'],'prompt':'Paper sculpture in daylight'}
    if not any('text-to-video' in s['mode'] for s in spec['channels'].values()):
        params['images']=[{'url':URL,'role':'reference_image'}]
    return params


@pytest.fixture(autouse=True)
def configure(monkeypatch):
    monkeypatch.setenv('TOKEN6688_VIDEO_STABLE_API_KEY','stable-only-key')
    monkeypatch.setenv('TOKEN6688_VIDEO_API_KEY','old-video-key')
    monkeypatch.setattr(PricingService,'_load_global_policy',lambda:GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs,'read_tariff',lambda *a:None)


@pytest.mark.parametrize('code',v.STABLE_MODELS)
def test_variant_resolves_and_exact_params_reach_adapter(code):
    handler,ctx=VideoFactory().get_model(v.STABLE_PROVIDER+'/'+code)
    body=handler.build_params(VideoGenerateRequest(model=code,**values(code)),ctx)
    spec=v.STABLE_MODELS[code]
    assert body['model']==spec['model']
    assert set(body['params']['lane_ids']) <= set(spec['channels'])
    assert body['params'].get('quality')==spec['fixed_quality']
    assert provider_family('image_to_video',ctx.provider_code)=='video'
    assert v.pricing(code)['provider_price_snapshot']['key_name']=='视频稳定'
    assert spec['name'].startswith(('SD2.0', 'seedance2.5', 'HappyWan'))


@pytest.mark.parametrize('suffix,params',[
    ('seedance-2-0-mini',{'resolution':'1080p'}),
    ('seedance-2-0-promo-mini',{'provider_options':{'quality':'标准'}}),
    ('seedance-2-0-special-fast',{'duration':5}),
    ('seedance-2-0-manju-special',{'duration':5}),
    ('seedance-2-5-special',{'duration':15}),
    ('seedance-2-5-special-flash',{'resolution':'480p','images':[{'url':URL}]}),
    ('seedance-2-5-special-flash',{}),
    ('seedance-2-0',{'images':[{'url':'asset://asset-private'}]}),
    ('seedance-2-0',{'generation_mode':'video_extend'}),
    ('seedance-2-0',{'generation_mode':'video_edit','videos':[URL],'provider_options':{'videos_durations':[6]}}),
    ('seedance-2-0-special-mini',{'images':[{'url':URL}],'videos':[URL],'provider_options':{'videos_durations':[3]}}),
    ('seedance-2-0',{'images':[{'url':URL}],'videos':[URL],'audios':[URL],'provider_options':{'videos_durations':[10],'audios_durations':[6]}}),
    ('seedance-2-0',{'ratio':'adaptive'}),
])
def test_unsupported_combinations_stop_before_network(monkeypatch,suffix,params):
    monkeypatch.setattr(httpx,'request',lambda *a,**k:pytest.fail('Must not send a paid request'))
    with pytest.raises(Token6688Error):v.build_body(PREFIX+suffix,params)


def test_30_second_reference_prices_both_selected_standard_channels(monkeypatch):
    code=PREFIX+'seedance-2-5-special'
    def transport(method,url,**kw):
        assert url.endswith('/v1/pricing-estimate')
        assert kw['headers']['Authorization']=='Bearer stable-only-key'
        lanes=kw['json']['pinned_lane_ids']
        assert set(lanes)=={'seedance-2-5-special@MGIP:default','seedance-2-5-special@H25Q:default'}
        return httpx.Response(200,json={'channels':[{'lane':x,'effective_total_rmb':str(p)} for x,p in zip(lanes,[Decimal('4.4982'),Decimal('12.852')])]})
    monkeypatch.setattr(httpx,'request',transport)
    q=PricingService.calculate_quote(v.pricing(code),v.STABLE_MODELS[code]['defaults'],[{'role':'reference_image','public_url':URL}],'P',model_code=code,model_type='video')
    assert q.provider_cost_cny==Decimal('12.852')
    assert q.sale_amount_cny==Decimal('20.5632')
    monkeypatch.setattr(httpx,'request',lambda *a,**k:pytest.fail('Settlement uses durable receipt'))
    settled=PricingService.calculate_settlement(q.pricing_snapshot,{'provider_cost_cny':'4.4982','provider_channel_id':'seedance-2-5-special@MGIP:default'})
    assert settled.sale_amount_cny==q.sale_amount_cny
    assert settled.provider_cost_cny==Decimal('4.4982')
    assert settled.pricing_snapshot['settlement_result']['pricing_cost_basis_cny']=='12.852'
    snapshot={**settled.pricing_snapshot,'provider':{'code':v.STABLE_PROVIDER}}
    accounting=task_cost({'status':'success','model__provider__code':v.STABLE_PROVIDER,'model__code':code,'pricing_snapshot':snapshot})
    assert accounting['cost_cny']==Decimal('4.498200')
    assert accounting['provider_code']==v.STABLE_PROVIDER and accounting['cost_source']=='settled'


def test_missing_stable_key_never_uses_old_key(monkeypatch):
    monkeypatch.delenv('TOKEN6688_VIDEO_STABLE_API_KEY',raising=False)
    monkeypatch.setattr(httpx,'request',lambda *a,**k:pytest.fail('Cannot use another key'))
    with pytest.raises(Token6688Error,match='TOKEN6688_VIDEO_STABLE_API_KEY'):
        v.call_for_provider(v.STABLE_PROVIDER,'GET','/v1/tasks/existing')


def test_accepted_job_restarts_with_get_and_retains_actual_account_cost(monkeypatch):
    code=PREFIX+'seedance-2-0-mini';calls=[]
    handler,ctx=VideoFactory().get_model(v.STABLE_PROVIDER+'/'+code)
    def transport(method,url,**kw):
        calls.append(method)
        assert kw['headers']['Authorization']=='Bearer stable-only-key'
        if method=='POST':return httpx.Response(200,json={'task_id':'stable-accepted'})
        return httpx.Response(200,json={'id':'stable-accepted','status':'completed','is_final':True,'output_url':'https://example.com/result.mp4','channel_id':'seedance-2-0-official@TPR:default','billing':{'actual_cost_credits':'0.37'}})
    monkeypatch.setattr(httpx,'request',transport)
    job=handler.submit_job(VideoGenerateRequest(model=code,**values(code)),ctx)
    restarted,_=VideoFactory().get_model(v.STABLE_PROVIDER+'/'+code)
    result=restarted.poll_job(job.provider_task_id,job.provider_state,ctx)
    assert calls==['POST','GET']
    assert result.result['usage']['provider_cost_cny']=='0.37'
    assert result.result['provider_name']==v.STABLE_PROVIDER


def test_lost_submit_never_replays_other_selected_lanes(monkeypatch):
    code=PREFIX+'seedance-2-0-mini';calls=[]
    handler,ctx=VideoFactory().get_model(v.STABLE_PROVIDER+'/'+code)
    def transport(method,url,**kw):
        calls.append(kw['json'])
        return httpx.Response(500,json={'error':{'code':'upstream_failure'}})
    monkeypatch.setattr(httpx,'request',transport)
    with pytest.raises(AiendError) as caught:handler.submit_job(VideoGenerateRequest(model=code,**values(code)),ctx)
    assert len(calls)==1 and len(calls[0]['params']['lane_ids'])==3
    assert caught.value.provider_error['submission_uncertain'] is True
    with pytest.raises(ProviderSubmissionUnknown):
        advance_provider_job(family='video',model=v.STABLE_PROVIDER+'/'+code,payload={},saved={'phase':'unknown'},call=lambda *_:pytest.fail('No replay'),persist=lambda *_:None)


def test_partial_stable_quote_cannot_silently_reduce_highest_cost(monkeypatch):
    calls=[]
    def fail(method,url,**kw):calls.append(url);return httpx.Response(503,json={})
    monkeypatch.setattr(httpx,'request',fail)
    code=PREFIX+'seedance-2-0-mini'
    with pytest.raises(BackendError):PricingService.calculate_quote(v.pricing(code),v.STABLE_MODELS[code]['defaults'],[],'P',model_code=code,model_type='video')
    assert len(calls)==1


def test_edit_uses_reference_duration_and_audio_toggle_is_preserved():
    body=v.build_body(PREFIX+'seedance-2-0',{'generation_mode':'video_edit','duration':5,'generate_audio':False,'images':[{'url':URL}], 'videos':[URL],'provider_options':{'videos_durations':[9]}})
    assert body['params']['duration']==9 and body['params']['generate_audio'] is False
    assert body['params']['mode']=='edit'


def test_standard_25_first_frame_requires_the_h25q_lane():
    body=v.build_body(PREFIX+'seedance-2-5-special',{'images':[{'url':URL,'role':'first_frame'}]})
    assert body['params']['lane_ids']==['seedance-2-5-special@H25Q:default']


def test_high_reference_count_does_not_leak_to_nine_image_lane():
    body=v.build_body(PREFIX+'seedance-2-5-special',{'images':[{'url':URL}]*10})
    assert body['params']['lane_ids']==['seedance-2-5-special@MGIP:default']


@pytest.mark.parametrize('suffix,legacy',[('seedance-2-0','jinchuan-seedance-2-0'),('seedance-2-0-fast','jinchuan-seedance-2-0-fast'),('seedance-2-0-mini','jinchuan-seedance-2-0-mini')])
@pytest.mark.parametrize('reverse',[False,True])
def test_stable_official_routes_preserve_old_clients_and_can_use_legacy_backup(suffix,legacy,reverse):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
    from applications.hidata_backend.hidata_common_backend.src.service.model_route_compatibility import route_preserves_request
    a=SimpleNamespace(code=PREFIX+suffix,provider=SimpleNamespace(code=v.STABLE_PROVIDER))
    b=SimpleNamespace(code=legacy,provider=SimpleNamespace(code='jinchuan'))
    if reverse:a,b=b,a
    task=SimpleNamespace(model=a,task_type='image_to_video',params={'resolution':'720p','ratio':'16:9','duration':12.0,'generation_mode':'omni_reference','generate_audio':True},input_files=[{'role':'reference_image','public_url':URL}],prompt='A blue cube',negative_prompt=None,pricing_snapshot={})
    assert route_preserves_request(task,b,build_generation_provider_payload)
    def changed(execution):
        p=build_generation_provider_payload(execution)
        if execution.model is b:p['prompt'] += ' Change the subject.'
        return p
    assert not route_preserves_request(task,b,changed)
