"""MAGI contracts are offline fixtures, not a paid provider smoke test."""
from copy import deepcopy
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.magi_models import MODELS, SALE, capabilities, pricing
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException as BackendError
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import token6688 as api


@pytest.fixture(autouse=True)
def policy(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *args: None)
    monkeypatch.setenv("TOKEN6688_API_KEY", "test-only-key")
    monkeypatch.setenv("TOKEN6688_ENDPOINT", "https://wxs.token6688.com")


def resolved(code="magi-2"):
    return VideoFactory().get_model("token6688/" + code)


@pytest.mark.parametrize("code", MODELS)
@pytest.mark.parametrize("audio", [True, False])
@pytest.mark.parametrize("mode", ["text", "first", "reference"])
def test_legacy_audio_toggle_allows_estimate_and_submit_without_changing_references(monkeypatch, code, audio, mode):
    from applications.hidata_backend.hidata_common_backend.src.service.magi_pricing import quoted_config
    bodies = []
    def transport(method, url, **kw):
        bodies.append((url.rsplit('/', 1)[-1], kw['json']))
        return httpx.Response(200, json={'effective_total_rmb':'2', 'max_effective_total_rmb':'3'}
                              if url.endswith('/pricing-estimate') else {'task_id':'accepted-legacy-audio'})
    monkeypatch.setattr(httpx, 'request', transport)
    files = []
    if mode == 'first':
        files = [{'role':'first_frame', 'public_url':'https://example.com/first.png'}]
    elif mode == 'reference':
        files = [{'role':'reference_image', 'public_url':'https://example.com/1.png'},
                 {'role':'reference_image', 'public_url':'https://example.com/2.png'},
                 {'role':'reference_video', 'public_url':'https://example.com/v.mp4', 'duration':3},
                 {'role':'reference_audio', 'public_url':'https://example.com/a.mp3', 'duration':2}]
    params = {'duration':4, 'resolution':'1080p', 'ratio':'16:9', 'generate_audio':audio}
    quoted = quoted_config(code, pricing(), params, files, '产品展示', Decimal('7.2'))
    values = {**params, 'images':[{'url':v['public_url'], 'role':v['role']} for v in files if v['role'] in {'first_frame','reference_image'}],
              'videos':[v['public_url'] for v in files if v['role']=='reference_video'],
              'audios':[v['public_url'] for v in files if v['role']=='reference_audio']}
    handler, context = resolved(code)
    job = handler.submit_job(VideoGenerateRequest(model=code, prompt='产品展示', **values), context)
    assert job.provider_task_id == 'accepted-legacy-audio' and job.state == 'submitted'
    assert quoted['quote_rule']['quote_amount_cny'] == '3'
    assert params['generate_audio'] is audio
    assert [path for path, _ in bodies] == ['pricing-estimate', 'generate']
    estimate, submitted = [body['params'] for _, body in bodies]
    assert 'generate_audio' not in estimate and 'generate_audio' not in submitted
    assert {k:v for k,v in estimate.items() if k != 'video_total_duration_sec'} == submitted
    assert submitted['mode'] == {'text':'text-to-video','first':'first-frame','reference':'reference'}[mode]
    assert submitted['audios'] == values['audios'] and submitted['videos'] == values['videos']


@pytest.mark.parametrize("code", MODELS)
@pytest.mark.parametrize("duration", [4, 12, 30])
def test_live_cost_markup_reserves_ceiling_and_settles_receipt(monkeypatch, code, duration):
    calls = []
    def transport(method, url, **kw):
        calls.append((method, url, kw))
        cost = str(Decimal("0.3") * duration) if code == "magi-2" else "5"
        return httpx.Response(200, json={"effective_total_rmb": cost, "max_effective_total_rmb": "10"})
    monkeypatch.setattr(httpx, "request", transport)
    q = PricingService.calculate_quote(pricing(), {"duration": duration}, [], "Product", model_code=code, model_type="video")
    assert q.provider_cost_cny == 10 and q.sale_amount_cny == 16 and q.point == 1600
    body = calls[0][2]["json"]
    assert calls[0][:2] == ("POST", "https://wxs.token6688.com/v1/pricing-estimate")
    assert body["model"] == code and body["params"]["duration"] == duration
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: pytest.fail("Accepted tasks use saved tariff"))
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: pytest.fail("Accepted tasks use saved FX"))
    for usage, expected in [({"provider_cost_cny": "5"}, Decimal("8")), ({"provider_cost_usd": "0.5"}, Decimal("5.76"))]:
        settled = PricingService.calculate_settlement(q.pricing_snapshot, usage)
        assert settled.sale_amount_cny == expected
        assert settled.point == int(expected * 100)
    with pytest.raises(BackendError):
        PricingService.calculate_settlement(q.pricing_snapshot, {})


@pytest.mark.parametrize("module", list(tariffs.MODULES))
def test_all_modules_default_to_cost_times_1_6_without_changing_admin_tariffs(monkeypatch, module):
    config, context = tariffs.commercial_context(module=module, model_code="magi-2", media_type="video", pricing_config=pricing())
    assert context["sale"] == SALE and config == pricing()
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: tariffs.ModuleTariff(revision=4, sale={"mode": "multiplier", "multiplier": "1.8"}))
    assert tariffs.commercial_context(module=module, model_code="magi-2", media_type="video", pricing_config=pricing())[1]["sale"]["multiplier"] == "1.8"


def test_estimate_includes_all_materials_and_reference_seconds(monkeypatch):
    bodies = []
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: bodies.append(kw["json"]) or httpx.Response(200, json={"effective_total_rmb": "4.5"}))
    files = [{"role": role, "public_url": "https://example.com/" + name, "duration": seconds}
             for role, name, seconds in [("reference_image", "i.png", None), ("reference_video", "v.mp4", 4.25), ("reference_audio", "a.mp3", 2)]]
    q = PricingService.calculate_quote(pricing(), {"duration": 5}, files, "@图片1 @视频1 @音频1", model_code="magi-2", model_type="video")
    assert q.point == 720
    p = bodies[0]["params"]
    assert p["video_total_duration_sec"] == 4.25 and p["mode"] == "reference"
    assert (len(p["images"]), len(p["videos"]), len(p["audios"])) == (1, 1, 1)
    task = SimpleNamespace(model=SimpleNamespace(code="magi-2", provider=SimpleNamespace(code="token6688")),
                           task_type="image_to_video", prompt="@图片1 @视频1 @音频1", params={"duration": 5, "ratio": "9:16"},
                           input_files=files, negative_prompt=None)
    body = resolved()[0].build_params(VideoGenerateRequest.model_validate(build_generation_provider_payload(task)), resolved()[1])
    assert body["prompt"] == bodies[0]["prompt"]
    for key in ("images", "videos", "audios", "mode", "duration", "resolution"):
        assert body["params"][key] == p[key]


@pytest.mark.parametrize("code", MODELS)
@pytest.mark.parametrize("mode", ["text", "first", "reference", "last"])
def test_modes_and_material_order(code, mode):
    handler, context = resolved(code)
    values = {}
    if mode != "text":
        values["images"] = [{"url": "https://example.com/first.png", "role": "reference_image" if mode == "reference" else "first_frame"}]
    if code.endswith("special") and mode == "reference":
        values["images"].append({"url":"https://example.com/second.png", "role":"reference_image"})
    if mode == "last":
        values["images"].insert(0, {"url": "https://example.com/last.png", "role": "last_frame"})
    if code.endswith("special") and mode == "last":
        with pytest.raises(BusinessException):handler.build_params(VideoGenerateRequest(model=code, prompt="P", **values), context)
        return
    body = handler.build_params(VideoGenerateRequest(model=code, prompt="P", **values), context)
    assert body["params"]["mode"] == {"text":"text-to-video", "first":"first-frame", "reference":"reference", "last":"first-last"}[mode]
    if mode == "last":assert body["params"]["images"] == ["https://example.com/first.png", "https://example.com/last.png"]
    assert get_model_capabilities(code) == capabilities(code)


@pytest.mark.parametrize("values", [
    {"resolution":"720p"}, {"duration":3}, {"duration":31}, {"ratio":"adaptive"}, {"fps":24},
    {"images":[{"url":"https://example.com/i.png"}]*11}, {"audios":["https://example.com/a.mp3"]*5},
    {"images":[{"url":"asset://asset-test"}]}, {"provider_options":{"model":"other"}},
    {"images":[{"url":"https://example.com/i.png", "role":"last_frame"}]},
    {"images":[{"url":"https://example.com/i.png", "role":"first_frame"}], "videos":["https://example.com/v.mp4"]},
])
def test_unsupported_requests_fail_before_paid_submit(monkeypatch, values):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("No paid POST"))
    h, c = resolved()
    with pytest.raises(BusinessException):h.submit_job(VideoGenerateRequest(model="magi-2", prompt="P", **values), c)


@pytest.mark.parametrize("bad", [None, "NaN", "Infinity", -1, True])
def test_invalid_live_prices_never_become_free_jobs(monkeypatch, bad):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: httpx.Response(200, json={"effective_total_rmb":bad}))
    with pytest.raises(BackendError):PricingService.calculate_quote(pricing(), {}, [], "P", model_code="magi-2", model_type="video")


def test_missing_key_blocks_quote_without_network(monkeypatch):
    monkeypatch.setenv("TOKEN6688_API_KEY", "")
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("No request without key"))
    with pytest.raises(BackendError, match="TOKEN6688_API_KEY"):
        PricingService.calculate_quote(pricing(), {}, [], "P", model_code="magi-2", model_type="video")


@pytest.mark.parametrize("receipt", [{"usage":{"cost_rmb":"1.25"}}, {"billing":{"actual_cost_micro_usd":125000}}])
def test_envelope_acceptance_checkpoint_review_and_receipt(monkeypatch, receipt):
    calls = []
    replies = [{"code":200,"data":{"task_id":"paid/id","status":"pending"}},
               {"id":"paid/id","status":"needs_review","is_final":False},
               {"id":"paid/id","status":"completed","is_final":True,"output_url":"https://example.com/result.mp4", "duration_seconds":840, **receipt}]
    def transport(method, url, **kw):
        calls.append((method, url, kw))
        return httpx.Response(200, json=replies.pop(0))
    monkeypatch.setattr(httpx, "request", transport)
    h, c = resolved()
    job = h.submit_job(VideoGenerateRequest(model="magi-2", prompt="P"), c)
    assert job.provider_task_id == "paid/id" and job.result is None
    job = h.poll_job(job.provider_task_id, job.provider_state, c)
    assert job.state == "processing"
    done = h.poll_job(job.provider_task_id, job.provider_state, c)
    assert done.result["usage"]["requested_video_duration"] == 5
    assert done.result["videos"][0]["url"] == "https://example.com/result.mp4"
    assert calls[-1][1].endswith("/v1/tasks/paid%2Fid")
    assert len([c for c in calls if c[0] == "POST"]) == 1
    assert calls[0][2]["headers"]["Authorization"] == "Bearer test-only-key"


@pytest.mark.parametrize("response", [
    {"id":"paid", "status":"completed", "is_final":True, "output_url":"https://example.com/v.mp4"},
    {"id":"wrong", "status":"completed", "is_final":True},
])
def test_missing_receipt_or_wrong_id_is_retryable(monkeypatch, response):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: httpx.Response(200, json=response))
    h, c = resolved()
    with pytest.raises(BusinessException) as caught:h.poll_job("paid", {"requested_duration":5}, c)
    assert caught.value.status_code == 502


@pytest.mark.parametrize("response", [httpx.Response(503, text="private upstream page"), httpx.Response(200, text="not json"), httpx.Response(200,json={"status":"pending"})])
def test_uncertain_submission_is_not_resent(monkeypatch, response):
    calls = []
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: calls.append(a) or response)
    h,c = resolved()
    with pytest.raises(BusinessException) as caught:h.submit_job(VideoGenerateRequest(model="magi-2", prompt="P"), c)
    assert caught.value.status_code == 424 and caught.value.provider_error["submission_uncertain"]
    assert len(calls) == 1 and "private" not in str(caught.value)


def test_failed_job_remains_terminal(monkeypatch):
    monkeypatch.setattr(httpx,"request",lambda *a,**kw:httpx.Response(200,json={"id":"paid","status":"failed","is_final":True,"error":{"code":"sold_out","message":"capacity"}}))
    h,c=resolved("magi-2-special")
    with pytest.raises(BusinessException) as caught:h.poll_job("paid", {"requested_duration":12}, c)
    assert caught.value.status_code == 422 and caught.value.provider_error["provider_status"] == "failed"


def test_existing_fixed_snapshot_still_settles_without_provider_network(monkeypatch):
    monkeypatch.setattr(httpx,"request",lambda *a,**kw:pytest.fail("Existing models stay offline"))
    config={"version":1,"enabled":True,"currency":"CNY","cost_basis":"list","quote_rule":{"strategy":"fixed","price":"1"},"settlement_rule":{"strategy":"fixed","price":"1"}}
    q=PricingService.calculate_quote(config,{},[],"P",commercial={"sale":{"mode":"multiplier","multiplier":"2"}})
    assert PricingService.calculate_settlement(q.pricing_snapshot,{}).point == 200


@pytest.mark.parametrize("code", MODELS)
def test_browser_reference_modes_pass_business_preflight(code):
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskInputFileSchema
    model = SimpleNamespace(code=code, name=code, model_type="video", input_types=["text", "image", "video", "audio"], output_types=["video"], provider=SimpleNamespace(code="token6688"))
    GenerateService._validate_model_capabilities(model, "text_to_video", [])
    GenerateService._validate_model_capabilities(model, "image_to_video", [GenerateTaskInputFileSchema(file_id=1, role="first_frame")])
    GenerateService._validate_model_capabilities(model, "video_to_video", [GenerateTaskInputFileSchema(file_id=1, role="reference_image"), GenerateTaskInputFileSchema(file_id=2, role="reference_video")])
    if code == "magi-2":
        GenerateService._validate_model_capabilities(model, "image_to_video", [GenerateTaskInputFileSchema(file_id=1, role="first_frame"), GenerateTaskInputFileSchema(file_id=2, role="last_frame")])


@pytest.mark.parametrize("mode", ["video_edit", "video_extend"])
def test_unsupported_video_operations_do_not_get_substituted(monkeypatch, mode):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("No upstream call"))
    with pytest.raises(BackendError, match="不支持视频编辑或延长"):
        PricingService.calculate_quote(pricing(), {"generation_mode": mode}, [], "P", model_code="magi-2", model_type="video")


def test_magi_uses_checkpointed_jobs_for_all_video_task_types():
    from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import provider_family
    for task_type in ("text_to_video", "image_to_video", "video_to_video"):
        assert provider_family(task_type, "token6688") == "video"


def test_audio_upload_without_duration_is_preserved_in_real_estimate(monkeypatch):
    requests = []
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: requests.append(kw['json']) or httpx.Response(200, json={"effective_total_rmb": "5"}))
    files = [{"role":"reference_image","public_url":"https://example.com/1.jpg"},
             {"role":"reference_image","public_url":"https://example.com/2.jpg"},
             {"role":"reference_audio","public_url":"https://example.com/a.mp3"}]
    q = PricingService.calculate_quote(pricing(), {}, files, "P", model_code="magi-2-special", model_type="video")
    assert requests[0]["params"]["audios"] == ["https://example.com/a.mp3"]
    assert q.point == 800


def test_special_single_reference_image_is_rejected_before_network(monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: pytest.fail("No upstream request"))
    h,c = resolved("magi-2-special")
    with pytest.raises(BusinessException, match="两张参考图"):
        h.submit_job(VideoGenerateRequest(model="magi-2-special",prompt="P",images=[{"url":"https://example.com/1.jpg"}],videos=["https://example.com/v.mp4"]),c)


def test_cold_worker_registers_generation_foreign_key_targets():
    import subprocess,sys
    result = subprocess.run([sys.executable, "-c", "from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django; setup_django(); from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper, GenerateTask; assert GenerateTask._meta.get_field('model').target_field.name == 'id'; assert GenerateTask._meta.get_field('user').target_field.name == 'id'"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_persisted_video_summary_receipt_settles_without_losing_provider_cost(monkeypatch):
    monkeypatch.setattr(httpx, "request", lambda *a, **kw: httpx.Response(200, json={"effective_total_rmb":"3.213","max_effective_total_rmb":"3.238704"}))
    q=PricingService.calculate_quote(pricing(), {"duration":4}, [], "P", model_code="magi-2", model_type="video")
    # GenerateService stores the vendor's usage under result_summary.usage.
    summary={"output_count":1,"output_video_duration":4,"usage":{"provider_cost_usd":"0.44625","requested_video_duration":4}}
    settled=PricingService.calculate_settlement(q.pricing_snapshot,summary)
    assert q.point==519 and settled.point==515
    assert settled.provider_cost_cny==Decimal('3.213')
    assert settled.sale_amount_cny==Decimal('5.1408')
