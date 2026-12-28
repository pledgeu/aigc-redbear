from copy import deepcopy

from applications.hidata_backend.shared.providers import token6688_video as video
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import quoted_config


def test_one_unavailable_seedance_lane_does_not_block_priced_backup_lanes(monkeypatch):
    code = 'token6688-seedance-2-5-promo'
    spec = deepcopy(video.MODELS[code])
    schema = next(iter(spec['channels'].values()))
    lanes = [spec['model']+'@'+vendor+':default' for vendor in ('PRIMARY','BACKUP_A','BACKUP_B')]
    spec['channels'] = {lane: deepcopy(schema) for lane in lanes}
    monkeypatch.setitem(video.MODELS, code, spec)
    calls = []
    def estimate(method, path, *, json):
        selected = json['pinned_lane_ids']; calls.append(selected)
        if lanes[0] in selected:
            error = Token6688Error('所选渠道暂时不可用', 503)
            error.error_code = 'pinned_channel_unavailable'
            raise error
        return {'channels': [{'lane':lane,'effective_total_rmb':'2' if lane==lanes[1] else '3'} for lane in selected]}
    monkeypatch.setattr(video, 'call', estimate)
    config = quoted_config(code, {}, {'duration':5,'resolution':'720p','ratio':'16:9'}, [], 'A blue cube', 7)
    assert config['quote_rule']['channel_costs_cny'] == {lanes[1]:'2',lanes[2]:'3'}
    assert config['quote_rule']['quote_amount_cny'] == '3'
    assert any(lanes[1] in call for call in calls) and any(lanes[2] in call for call in calls)


def test_submission_uses_only_the_successfully_priced_snapshot_lanes():
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    code='token6688-seedance-2-5-promo';lane='seedance-2-5-promo@PS39:default'
    task=SimpleNamespace(model=SimpleNamespace(code=code,provider=SimpleNamespace(code=video.PROVIDER)),task_type='text_to_video',prompt='A tree',negative_prompt=None,input_files=[],params={'duration':5,'resolution':'720p','provider_options':{'_quoted_lane_ids':['untrusted']}},pricing_snapshot={'model_pricing':{'quote_rule':{'channel_costs_cny':{lane:'6.93'}}}})
    payload=build_generation_provider_payload(task)
    handler,context=VideoFactory().get_model(video.PROVIDER+'/'+code)
    assert handler.build_params(VideoGenerateRequest(**payload),context)['params']['lane_ids']==[lane]


def test_rejected_canvas_node_keeps_content_but_drops_running_intent():
    from applications.hidata_backend.hidata_common_backend.src.service.canvas_submission_failure import rejected_node
    node={'id':'n','status':'running','inputs':{'prompt':'A tree'},'data':{'generationRequestKey':'key','generationStage':'submitting'}}
    result=rejected_node(node,'key','当前算力紧张，请稍后重试。')
    assert result['status']=='failed' and result['inputs']==node['inputs']
    assert 'generationRequestKey' not in result['data']
    assert node['status']=='running'
    assert rejected_node(node,'another-key','error') is None
    assert rejected_node({**node,'taskId':'accepted'},'key','error') is None


def test_seedance_pre_send_failure_advances_one_lane_without_resending(monkeypatch):
    import httpx,json
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    monkeypatch.setenv('TOKEN6688_VIDEO_API_KEY','test')
    seen=[]
    def request(method,url,**kw):
        seen.append(kw['json']['params']['lane_ids'])
        if len(seen) == 1:
            raise httpx.ConnectTimeout("no connection")
        return httpx.Response(200,json={'task_id':'accepted-backup'})
    monkeypatch.setattr(httpx,'request',request)
    handler,context=VideoFactory().get_model(video.PROVIDER+'/token6688-seedance-2-5-promo')
    job=handler.submit_job(VideoGenerateRequest(model=context.model_code,prompt='A tree',resolution='720p',duration=5),context)
    assert job.provider_task_id=='accepted-backup'
    assert seen==[['seedance-2-5-promo@PS25:default'],['seedance-2-5-promo@PS39:default']]


def test_accepted_error_response_preserves_id_without_trying_another_lane(monkeypatch):
    import httpx
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    monkeypatch.setenv('TOKEN6688_VIDEO_API_KEY','test');seen=[]
    def request(*a,**kw):
        seen.append(kw);return httpx.Response(500,json={'data':{'task_id':'accepted-original'}})
    monkeypatch.setattr(httpx,'request',request)
    handler,context=VideoFactory().get_model(video.PROVIDER+'/token6688-seedance-2-5-promo')
    assert handler.submit_job(VideoGenerateRequest(model=context.model_code,prompt='A tree',resolution='720p',duration=5),context).provider_task_id=='accepted-original'
    assert len(seen)==1


def test_content_rejection_and_lost_response_never_switch_lanes(monkeypatch):
    import httpx,pytest
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    from applications.hidata_aiend.src.utils.exception import BusinessException
    monkeypatch.setenv('TOKEN6688_VIDEO_API_KEY','test')
    handler,context=VideoFactory().get_model(video.PROVIDER+'/token6688-seedance-2-5-promo')
    for kind in ['content','timeout','unparseable','redirect','gateway','conflict','empty_validation']:
        seen=[]
        def request(*a,**kw):
            seen.append(kw)
            if kind=='timeout':raise httpx.ReadTimeout('lost response')
            if kind=='unparseable':return httpx.Response(500, text='unavailable')
            if kind=='redirect':return httpx.Response(307, headers={'Location': 'https://other.invalid/'})
            if kind=='gateway':return httpx.Response(504, json={'error': {'code': 'gateway_timeout'}})
            if kind=='conflict':return httpx.Response(409, json={'error': {'code': 'duplicate_submission'}})
            if kind=='empty_validation':return httpx.Response(422, text='unexpected error')
            return httpx.Response(500,json={'error':{'code':'INPUT_CONTENT_POLICY_VIOLATION'}})
        monkeypatch.setattr(httpx,'request',request)
        with pytest.raises(BusinessException) as caught:handler.submit_job(VideoGenerateRequest(model=context.model_code,prompt='A tree',resolution='720p',duration=5),context)
        assert not caught.value.submission_rejected
        assert len(seen)==1
