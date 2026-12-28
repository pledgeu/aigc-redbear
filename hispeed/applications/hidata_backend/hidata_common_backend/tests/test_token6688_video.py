"""Selected-lane parameters, quote maximum, and durable receipt contracts."""
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.shared.providers import token6688_video as video
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException as BackendError
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest

URL = "https://example.com/ref.png"


def code(model):
    return "token6688-" + model


@pytest.fixture(autouse=True)
def policy(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: None)
    monkeypatch.setenv("TOKEN6688_VIDEO_API_KEY", "video-test-key")
    monkeypatch.setenv("TOKEN6688_API_KEY", "magi-test-key")


def estimate_response(body, prices=None):
    lanes = body["pinned_lane_ids"]
    return {"effective_total_rmb": "1", "max_effective_total_rmb": "999",
            "channels": [{"lane": lane, "effective_total_rmb": (prices or ["2", "5", "3"])[i]}
                         for i, lane in enumerate(lanes)]}


@pytest.mark.parametrize("model", video.MODELS)
def test_factory_default_envelope_matches_registered_capabilities(model):
    spec = video.MODELS[model]
    handler, context = VideoFactory().get_model(video.PROVIDER + "/" + model)
    values = {"images": [{"url": URL, "role": "first_frame"}]} if spec["model"] == "viduq4" else {}
    body = handler.build_params(VideoGenerateRequest(model=model, prompt="Product", **values), context)
    assert body["model"] == spec["model"]
    assert set(body["params"]["lane_ids"]) <= set(spec["channels"])
    assert body["params"]["resolution"] in video.capabilities(model)["resolutions"]


@pytest.mark.parametrize("model,values,expected", [
    ("kling-v4", {"duration": 5}, ["TIA:default"]),
    ("mu-video", {"duration": 10}, ["APM:default", "ORB:muse-fast", "ZQI:noface"]),
    ("mu-video", {"duration": 5}, ["ORB:muse-fast", "ZQI:noface"]),
    ("mu-video", {"duration": 10, "ratio": "3:2"}, ["APM:default"]),
    ("seedance-2-0-manju-special", {"duration": 15}, ["AZ2:default", "P244:default"]),
    ("seedance-2-0-manju-special", {"duration": 5}, ["AZ2:default"]),
    ("seedance-2-0-manju-special", {"ratio": "4:3"}, ["AZ2:default"]),
    ("seedance-2-5-special", {"resolution": "480p"}, ["TYWG:default"]),
    ("seedance-2-5-special", {"resolution": "720p"}, ["MGIP:default"]),
    ("wan-3-0", {"ratio": "3:4"}, ["VYL:default", "MTK:g43"]),
])
def test_only_compatible_selected_channels_can_route(model, values, expected):
    body = video.build_body(code(model), values)
    assert [lane.split("@", 1)[1] for lane in body["params"]["lane_ids"]] == expected


@pytest.mark.parametrize("model,values", [
    ("kling-v4", {"duration": 4}), ("kling-v4", {"ratio": "4:3"}),
    ("kling-v4", {"images": [{"url": URL, "role": "first_frame"}]}),
    ("seedance-2-5-promo", {"duration": 31}),
    ("seedance-2-5-special", {"duration": 15}),
    ("seedance-2-5-special", {"resolution": "1080p"}),
    ("seedance-2-5-special", {"images": [{"url": URL, "role": "first_frame"}]}),
    ("seedance-2-5-special", {"resolution": "480p", "videos": [URL], "provider_options": {"videos_durations": [2]}}),
    ("mu-video", {"duration": 20, "ratio": "3:2"}),
    ("mu-video", {"duration": 20, "images": [{"url": URL}] * 5}),
    ("viduq4", {}), ("viduq4", {"images": [{"url": URL}] * 3}),
    ("wan-3-0", {"duration": 20, "videos": [URL], "provider_options": {"videos_durations": [11]}}),
    ("wan-3-0", {"videos": [URL]}),
    ("kling-v4", {"audios": [URL]}),
    ("mu-video", {"provider_options": {"lane_id": "unselected"}}),
    ("mu-video", {"generation_mode": "video_edit"}),
])
def test_invalid_combinations_fail_before_paid_submit(monkeypatch, model, values):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("No paid request"))
    with pytest.raises(Token6688Error):
        video.build_body(code(model), values)


@pytest.mark.parametrize("resolution", ["540p", "720p", "1080p", "2k", "4k"])
@pytest.mark.parametrize("duration", [3, 16])
def test_vidu_resolution_duration_boundaries(resolution, duration):
    body = video.build_body(code("viduq4"), {"resolution": resolution, "duration": duration,
        "images": [{"url": URL, "role": "first_frame"}]})
    assert body["params"]["lane_ids"] == ["viduq4@BB6:default"]


def test_maximum_is_not_the_cheapest_or_unselected_global_ceiling_and_never_refunded(monkeypatch):
    calls = []
    def transport(method, url, **kwargs):
        calls.append(kwargs)
        return httpx.Response(200, json=estimate_response(kwargs["json"]))
    monkeypatch.setattr(httpx, "request", transport)
    model = code("mu-video")
    q = PricingService.calculate_quote(video.pricing(model), {}, [], "P", model_code=model, model_type="video")
    assert q.provider_cost_cny == 5 and q.sale_amount_cny == 8 and q.point == 800
    assert calls[0]["headers"]["Authorization"] == "Bearer video-test-key"
    assert len(q.pricing_snapshot["model_pricing"]["quote_rule"]["channel_costs_cny"]) == 3
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("Settlement must use saved quote"))
    for actual in ("1", "5", "9"):
        settled = PricingService.calculate_settlement(q.pricing_snapshot, {"provider_cost_cny": actual})
        assert settled.point == 800 and settled.sale_amount_cny == 8
        assert settled.provider_cost_cny == Decimal(actual)
        assert settled.pricing_snapshot["settlement_result"]["pricing_cost_basis_cny"] == "5"
    with pytest.raises(BackendError):
        PricingService.calculate_settlement(q.pricing_snapshot, {})


@pytest.mark.parametrize("kind", ["missing", "foreign", "duplicate", "negative", "nan", "zero"])
def test_missing_or_invalid_channel_cost_cannot_underprice(monkeypatch, kind):
    def transport(method, url, **kwargs):
        r = estimate_response(kwargs["json"])
        if kind == "missing": r["channels"].pop()
        if kind == "foreign": r["channels"][0]["lane"] = "unselected"
        if kind == "duplicate": r["channels"][0]["lane"] = r["channels"][1]["lane"]
        if kind in {"negative", "nan", "zero"}: r["channels"][0]["effective_total_rmb"] = {"negative": -1, "nan": "NaN", "zero": 0}[kind]
        return httpx.Response(200, json=r)
    monkeypatch.setattr(httpx, "request", transport)
    model = code("mu-video")
    with pytest.raises(BackendError):
        PricingService.calculate_quote(video.pricing(model), {}, [], "P", model_code=model, model_type="video")


def test_quote_and_generation_preserve_identical_media_duration_and_lanes(monkeypatch):
    model = code("wan-3-0")
    files = [{"public_url": URL, "role": "reference_image"},
             {"public_url": "https://example.com/v.mp4", "role": "reference_video", "duration": 3.2},
             {"public_url": "https://example.com/a.mp3", "role": "reference_audio", "duration": 2.3}]
    bodies = []
    def transport(method, url, **kwargs):
        bodies.append(kwargs["json"])
        return httpx.Response(200, json=estimate_response(kwargs["json"]) if url.endswith("pricing-estimate") else {"task_id": "accepted"})
    monkeypatch.setattr(httpx, "request", transport)
    params = {"duration": 5, "generation_mode": "omni_reference", "generate_audio": False}
    PricingService.calculate_quote(video.pricing(model), params, files, "@图片1 @视频1 @音频1", model_code=model, model_type="video")
    task = SimpleNamespace(model=SimpleNamespace(code=model, provider=SimpleNamespace(code=video.PROVIDER)),
        task_type="video_to_video", prompt="@图片1 @视频1 @音频1", params=params, input_files=files, negative_prompt=None)
    handler, context = VideoFactory().get_model(video.PROVIDER + "/" + model)
    job = handler.submit_job(VideoGenerateRequest.model_validate(build_generation_provider_payload(task)), context)
    assert job.provider_task_id == "accepted"
    estimate, submit = bodies
    assert estimate["pinned_lane_ids"] == submit["params"].pop("lane_ids")
    assert estimate["params"] == submit["params"]
    assert estimate["prompt"] == submit["prompt"] == task.prompt
    assert submit["params"]["video_total_duration_sec"] == 3.2
    assert submit["params"]["audio_total_duration_sec"] == 2.3


def test_requested_multiplier_overrides_stale_module_tariffs(monkeypatch):
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariffs.ModuleTariff(revision=3, sale={"mode": "multiplier", "multiplier": "2.5"}))
    for module in tariffs.MODULES:
        model = code("wan-3-0")
        assert tariffs.commercial_context(module=module, model_code=model, media_type="video", pricing_config=video.pricing(model))[1]["sale"] == video.SALE


def test_old_magi_receipts_still_price_at_actual_cost(monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: httpx.Response(200, json={"effective_total_rmb": "2", "max_effective_total_rmb": "5"}))
    from applications.hidata_backend.hidata_common_backend.src.config.magi_models import pricing
    q = PricingService.calculate_quote(pricing(), {}, [], "P", model_code="magi-2", model_type="video", commercial={"sale": video.SALE})
    assert PricingService.calculate_settlement(q.pricing_snapshot, {"provider_cost_cny": "2"}).point == 320
    assert "sale_basis" not in q.pricing_snapshot["model_pricing"]["settlement_rule"]
    assert "channel_costs_cny" not in q.pricing_snapshot["model_pricing"]["quote_rule"]
    assert "provider_price_snapshot" not in q.pricing_snapshot["model_pricing"]


@pytest.mark.parametrize("options", [
    {"skill_preset": "none"}, {"skill_preset": []}, {"skill_preset": ["none", "cut_on_action"]},
    {"skill_preset": ["cut_on_action", "cut_on_action"]}, {"skill_preset": ["unknown"]},
    {"mute_voice": "true"}, {"mode": "director", "style_preset": "none"},
])
def test_mu_optional_parameters_are_strict(options):
    with pytest.raises(Token6688Error):
        video.build_body(code("mu-video"), {"provider_options": options})


def test_mu_director_extend_and_optional_controls_keep_orb_lane_only():
    for values in (
        {"generation_mode": "director", "images": [{"url": URL}] * 6},
        {"generation_mode": "video_extend", "duration": 20, "videos": [URL], "images": [{"url": URL}], "provider_options": {"videos_durations": [10]}},
        {"provider_options": {"skill_preset": ["cut_on_action"], "style_preset": "2d_anime", "mute_voice": True}},
    ):
        assert video.build_body(code("mu-video"), values)["params"]["lane_ids"] == ["muse-video@ORB:muse-fast"]


def test_admin_samples_and_locked_tariffs_never_contact_provider(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import catalog_sample, validate_tariff
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("Admin inventory must stay offline"))
    for model in video.MODELS:
        sample = catalog_sample(model)
        assert Decimal(sample["sale_cny"]) == Decimal(sample["cost_cny"]) * Decimal("1.6")
        validate_tariff(model, tariffs.ModuleTariff(sale=video.SALE))
        for sale, cost in (({"mode": "fixed", "unit_price_cny": "1"}, None), ({"mode": "multiplier", "multiplier": "1.5"}, None), (video.SALE, video.pricing(model))):
            with pytest.raises(BackendError):
                validate_tariff(model, tariffs.ModuleTariff(sale=sale, cost_config=cost))


def test_dedicated_key_is_used_for_submit_poll_and_actual_receipt(monkeypatch):
    calls = []
    def transport(method, url, **kwargs):
        calls.append((method, kwargs["headers"]["Authorization"]))
        return httpx.Response(200, json={"task_id": "one", "status": "completed", "is_final": True,
            "output_url": "https://example.com/output.mp4", "usage": {"cost_rmb": "0.3"}})
    monkeypatch.setattr(httpx, "request", transport)
    model = code("wan-3-0")
    handler, context = VideoFactory().get_model(video.PROVIDER + "/" + model)
    job = handler.submit_job(VideoGenerateRequest(model=model, prompt="P"), context)
    assert job.state == "submitted"
    result = handler.poll_job(job.provider_task_id, job.provider_state, context)
    assert result.state == "completed" and result.result["usage"]["provider_cost_cny"] == "0.3"
    assert calls == [("POST", "Bearer video-test-key"), ("GET", "Bearer video-test-key")]


@pytest.mark.parametrize("model_code", video.MODELS)
def test_catalog_reference_modes_pass_business_preflight(model_code):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskInputFileSchema as File
    caps = video.capabilities(model_code)
    model = SimpleNamespace(code=model_code, name=model_code, model_type="video", input_types=["text", "image", "video", "audio"], output_types=["video"], provider=SimpleNamespace(code=video.PROVIDER))
    if "text_to_video" in caps["modes"]:
        GenerateService._validate_model_capabilities(model, "text_to_video", [])
    if "image_to_video" in caps["modes"]:
        GenerateService._validate_model_capabilities(model, "image_to_video", [File(file_id=1, role="first_frame")])
    if "first_last" in caps["modes"]:
        GenerateService._validate_model_capabilities(model, "image_to_video", [File(file_id=1, role="first_frame"), File(file_id=2, role="last_frame")])
    GenerateService._validate_model_capabilities(model, "image_to_video", [File(file_id=1, role="reference_image")])
    if caps["max_reference_videos"]:
        GenerateService._validate_model_capabilities(model, "video_to_video", [File(file_id=1, role="reference_video")])


def test_new_provider_uses_durable_jobs():
    from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import provider_family
    for task_type in ("text_to_video", "image_to_video", "video_to_video"):
        assert provider_family(task_type, video.PROVIDER) == "video"

@pytest.mark.parametrize('values', [
    {'duration':5}, {'duration':40}, {'duration':50}, {'ratio':'4:3'}, {'ratio':'3:4'},
])
def test_mu_director_rejects_mode_specific_parameters_before_payment(values):
    with pytest.raises(Token6688Error):
        video.build_body(code('mu-video'), {'generation_mode':'director', **values})


@pytest.mark.parametrize('model', ['viduq4', 'seedance-2-5-promo'])
def test_first_frame_does_not_override_image_ratio(model):
    body = video.build_body(code(model), {'ratio':'9:16', 'images':[{'url':URL,'role':'first_frame'}]})
    assert 'aspect_ratio' not in body['params']


def test_mu_extension_defaults_to_twenty_and_follows_source_geometry():
    body = video.build_body(code('mu-video'), {'generation_mode':'video_extend', 'videos':[URL],
        'provider_options':{'videos_durations':[10]}})
    assert body['params']['duration'] == 20
    assert 'aspect_ratio' not in body['params'] and 'resolution' not in body['params']

@pytest.mark.parametrize('resolution,estimate,reserve,actual,points', [
    ('720p','1.7350547003999999','2.0412504','1.888279',303),
    ('540p','0.809676','0.9525600000000001','0.894499',144),
])
def test_vidu_real_receipts_reserve_upper_bound_then_settle_exact_cost(monkeypatch, resolution, estimate, reserve, actual, points):
    def transport(method, url, **kwargs):
        return httpx.Response(200, json={'channels':[{'lane':'viduq4@BB6:default','effective_total_rmb':estimate}],
            'required_freeze_rmb':reserve,'billing_mode':'fixed_amount'})
    monkeypatch.setattr(httpx, 'request', transport)
    model=code('viduq4')
    q=PricingService.calculate_quote(video.pricing(model), {'duration':3,'resolution':resolution},
        [{'role':'first_frame','public_url':URL}], 'P', model_code=model, model_type='video')
    assert q.provider_cost_cny == Decimal(reserve)
    assert q.sale_amount_cny == Decimal(reserve)*Decimal('1.6')
    settled=PricingService.calculate_settlement(q.pricing_snapshot, {'provider_cost_cny':actual})
    assert settled.provider_cost_cny == Decimal(actual)
    assert settled.sale_amount_cny == Decimal(actual)*Decimal('1.6')
    assert settled.point == points and settled.point <= q.point
    assert q.pricing_snapshot['model_pricing']['quote_rule']['channel_costs_cny'] == {'viduq4@BB6:default':estimate}
    with pytest.raises(BackendError):
        PricingService.calculate_settlement(q.pricing_snapshot, {})


@pytest.mark.parametrize('reserve', [None, 'NaN', -1, 0, '1.7'])
def test_vidu_missing_or_understated_reserve_stops_quote(monkeypatch, reserve):
    monkeypatch.setattr(httpx,'request',lambda *a,**k:httpx.Response(200,json={
        'channels':[{'lane':'viduq4@BB6:default','effective_total_rmb':'1.7350547'}], 'required_freeze_rmb':reserve}))
    with pytest.raises(BackendError):
        model=code('viduq4')
        PricingService.calculate_quote(video.pricing(model), {}, [{'role':'first_frame','public_url':URL}], 'P', model_code=model,model_type='video')


def test_video_accounting_uses_exact_account_credits_not_platform_fx(monkeypatch):
    model=code('viduq4');handler,context=VideoFactory().get_model(video.PROVIDER+'/'+model)
    task={'id':'one','status':'completed','is_final':True,'output_url':'https://example.com/output.mp4',
        'channel_id':'viduq4@BB6:default','billing':{'actual_cost_credits':'1.888279','actual_cost_micro_usd':262261,'credits_per_usd':'7.2'}}
    monkeypatch.setattr(handler,'_request',lambda *a,**k:task)
    result=handler.poll_job('one',{'requested_duration':3},context)
    usage=result.result['usage']
    assert usage['provider_cost_cny'] == '1.888279'
    assert usage['provider_cost_source'] == 'billing.actual_cost_credits'
    assert usage['provider_channel_id'] == 'viduq4@BB6:default'
    assert usage['provider_cost_usd'] == '0.262261'
    assert usage['provider_credits_per_usd'] == '7.2'

@pytest.mark.parametrize('billing', [
    {'actual_cost_credits':'NaN','actual_cost_micro_usd':262261,'credits_per_usd':7.2},
    {'actual_cost_micro_usd':262261},
    {'actual_cost_micro_usd':262261,'credits_per_usd':0},
])
def test_missing_or_invalid_account_receipt_never_uses_platform_exchange_rate(monkeypatch,billing):
    from applications.hidata_aiend.src.utils.exception import BusinessException
    model=code('viduq4');handler,context=VideoFactory().get_model(video.PROVIDER+'/'+model)
    monkeypatch.setattr(handler,'_request',lambda *a,**k:{'id':'one','status':'completed','is_final':True,
        'output_url':'https://example.com/video.mp4','billing':billing})
    with pytest.raises(BusinessException):
        handler.poll_job('one',{'requested_duration':3},context)


def test_vidu_admin_inventory_records_actual_not_reserved_or_estimated_cost():
    from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import catalog_sample
    model=code('viduq4');sample=catalog_sample(model)
    assert sample['source']=='verified_receipt' and sample['cost_cny']=='0.894499'
    assert sample['sale_cny']=='1.4311984'
    receipts=video.pricing(model)['provider_price_snapshot']['verified_receipts']
    assert {row['actual_cost_cny'] for row in receipts} == {'0.894499','1.888279'}
    assert all(row['actual_cost_cny'] != row['reserved_cost_cny'] for row in receipts)


def test_vidu_settlement_charges_actual_markup_and_refunds_reserve(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import BillingMapper
    model=code('viduq4')
    monkeypatch.setattr(httpx,'request',lambda *a,**k:httpx.Response(200,json={
        'channels':[{'lane':'viduq4@BB6:default','effective_total_rmb':'1.7350547003999999'}], 'required_freeze_rmb':'2.0412504'}))
    q=PricingService.calculate_quote(video.pricing(model), {'duration':3,'resolution':'720p'},
        [{'role':'first_frame','public_url':URL}], 'P', model_code=model,model_type='video')
    settled=PricingService.calculate_settlement(q.pricing_snapshot, {'provider_cost_cny':'1.888279'})
    account=SimpleNamespace(balance=100,frozen_balance=q.point)
    transaction=SimpleNamespace(change_amount=-q.point,metadata={},save=lambda **kw:None); refunds=[]
    monkeypatch.setattr(BillingMapper,'get_point_account_for_update',lambda _:account)
    monkeypatch.setattr(BillingMapper,'update_point_account',lambda _:None)
    monkeypatch.setattr(BillingMapper,'get_related_point_transaction',lambda **kw:transaction if kw['transaction_type']=='task_cost' else None)
    monkeypatch.setattr(BillingMapper,'create_point_transaction',refunds.append)
    task=SimpleNamespace(id=1,user_id=2,task_id='Vidu-reconciled',quoted_point=q.point,pricing_snapshot=q.pricing_snapshot)
    assert q.point==327 and GenerateService._settle_points(task,settled.point)==303
    assert account.balance==124 and account.frozen_balance==0
    assert len(refunds)==1 and refunds[0].change_amount==24
    # Already accepted legacy fixed quotes remain unchanged; their actual cost
    # is still recorded, and this migration does not retroactively bill users.
    old=q.pricing_snapshot
    old['model_pricing']['settlement_rule'].update(sale_basis='selected_channel_max',quote_amount_cny='1.7350547003999999')
    legacy=PricingService.calculate_settlement(old,{'provider_cost_cny':'1.888279'})
    assert legacy.point==278 and legacy.provider_cost_cny==Decimal('1.888279')


@pytest.mark.parametrize('model', video.MODELS)
def test_uploaded_reference_snapshots_preserve_provider_urls_order_and_roles(model):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
    pairs = [(SimpleNamespace(ark_portrait_asset_id=None, role='reference_image'),
        SimpleNamespace(id=i, public_url=f'https://example.com/uploaded/{i}.png', metadata={},
            file_type='image', mime_type='image/png', file_ext='.png', file_size=2048)) for i in [41,42]]
    snapshots = GenerateService._build_input_file_snapshots(pairs)
    assert FileService.build_client_access_url(pairs[0][1]) == '/api/upload/content/41'
    task = SimpleNamespace(model=SimpleNamespace(code=model,provider=SimpleNamespace(code=video.PROVIDER)),
        task_type='image_to_video',prompt='Use both references',params={**video.MODELS[model]['defaults'],
            'generation_mode':'omni_reference'},input_files=snapshots,negative_prompt=None)
    handler,context = VideoFactory().get_model(video.PROVIDER+'/'+model)
    body = handler.build_params(VideoGenerateRequest.model_validate(build_generation_provider_payload(task)),context)
    assert body['params']['images'] == [record.public_url for _,record in pairs]
    assert body['params']['mode'] == 'reference'
    assert all(url.startswith('https://') for url in body['params']['images'])


@pytest.mark.parametrize('model,resolution,count', [('viduq4','540p',3),('seedance-2-5-special','480p',11)])
def test_reference_overflow_is_rejected_before_paid_submission(monkeypatch,model,resolution,count):
    from applications.hidata_aiend.src.utils.exception import BusinessException
    monkeypatch.setattr(httpx,'request',lambda *a,**k:pytest.fail('invalid references reached supplier'))
    name=code(model);handler,context=VideoFactory().get_model(video.PROVIDER+'/'+name)
    with pytest.raises(BusinessException):
        handler.submit_job(VideoGenerateRequest(model=name,prompt='References',resolution=resolution,
            images=[{'url':f'https://example.com/{i}.png','role':'reference_image'} for i in range(count)]),context)


@pytest.mark.parametrize("model", video.MODELS)
def test_canvas_integral_json_durations_keep_the_exact_provider_envelope(model):
    values = {**video.MODELS[model]["defaults"]}
    if model == "token6688-viduq4":
        values["images"] = [{"url": URL, "role": "first_frame"}]
    expected = video.build_body(model, values)
    values["duration"] = float(values["duration"])
    actual = video.build_body(model, values)
    assert actual == expected
    assert type(actual["params"]["duration"]) is int


@pytest.mark.parametrize("duration", [4.5, float("nan"), float("inf"), -float("inf"), True, False, "4"])
def test_canvas_duration_normalization_never_rounds_invalid_values(duration):
    with pytest.raises(Token6688Error):
        video.build_body("token6688-seedance-2-5-promo", {"duration": duration})
