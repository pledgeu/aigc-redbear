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
            raise Token6688Error('所选渠道暂时不可用', 503, upstream_status=422,
                                 error_code='pinned_channel_unavailable')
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


def test_seedance_received_failure_advances_one_lane_without_resending(monkeypatch):
    import httpx,json
    from applications.hidata_aiend.src.factory.video_factory import VideoFactory
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    monkeypatch.setenv('TOKEN6688_VIDEO_API_KEY','test')
    seen=[]
    def request(method,url,**kw):
        seen.append(kw['json']['params']['lane_ids'])
        return httpx.Response(500,text='unavailable') if len(seen)==1 else httpx.Response(200,json={'task_id':'accepted-backup'})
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
    for kind in ['content','timeout']:
        seen=[]
        def request(*a,**kw):
            seen.append(kw)
            if kind=='timeout':raise httpx.ReadTimeout('lost response')
            return httpx.Response(500,json={'error':{'code':'INPUT_CONTENT_POLICY_VIOLATION'}})
        monkeypatch.setattr(httpx,'request',request)
        with pytest.raises(BusinessException):handler.submit_job(VideoGenerateRequest(model=context.model_code,prompt='A tree',resolution='720p',duration=5),context)
        assert len(seen)==1


def test_missing_stable_lane_must_be_confirmed_unavailable_before_exclusion(monkeypatch):
    import pytest
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
    code = 'token6688-stable-seedance-2-0-fast'
    lanes = list(video.STABLE_MODELS[code]['channels'])
    blocked = lanes[1]
    reason = 'pinned_channel_unavailable'
    def estimate(provider, method, path, *, json):
        assert provider == video.STABLE_PROVIDER and path == '/v1/pricing-estimate'
        selected = json['pinned_lane_ids']
        if selected == [blocked]:
            raise Token6688Error('not quoted', 503, upstream_status=422, error_code=reason)
        return {'channels': [{'lane': lane, 'effective_total_rmb': str(1+i)}
                             for i, lane in enumerate(selected) if lane != blocked]}
    monkeypatch.setattr(video, 'call_for_provider', estimate)
    params = video.STABLE_MODELS[code]['defaults']
    quote = quoted_config(code, {}, params, [], 'Sky', 7)['quote_rule']
    costs = quote['channel_costs_cny']
    assert set(costs) == set(lanes) - {blocked}
    assert quote['quote_amount_cny'] == '3'
    assert video.build_body(code, {**params, 'provider_options': {'_quoted_lane_ids': list(costs)}})['params']['lane_ids'] == list(costs)
    reason = 'unknown'
    with pytest.raises(BusinessException):
        quoted_config(code, {}, params, [], 'Sky', 7)


def test_canvas_audio_limit_is_actionable_without_disclosing_provider_details():
    import pytest
    from applications.hidata_backend.hidata_common_backend.src.service.canvas_submission_failure import rejection_message
    with pytest.raises(Token6688Error) as error:
        video.build_body('token6688-seedance-2-5-special', {
            'images': [{'url': 'https://example.org/p.jpg'}],
            'audios': ['https://example.org/a.mp3'], 'provider_options': {'audios_durations': [24.26775]},
        })
    assert rejection_message(str(error.value)) == '参考音频总时长超过15秒，请裁剪后重试。'
    assert rejection_message(str(error.value) + ' FullCup credentials') == '当前算力紧张，请稍后重试。'
