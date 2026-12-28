"""A1 must keep its own identity, capabilities and immutable 80 point/second sale."""
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import A1_MODEL_CODE, A1_MODEL_ID, A1_SALE, a1_capabilities, a1_pricing
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import XiaojuziA1Video
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.mark.parametrize('duration', [4, 5, 15, 30])
def test_a1_quote_settlement_and_future_tariff_changes(monkeypatch, duration):
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: None)
    config, commercial = tariffs.commercial_context(module='canvas', model_code=A1_MODEL_CODE, media_type='video', pricing_config=a1_pricing())
    assert commercial['sale'] == A1_SALE
    q = PricingService.calculate_quote(config, {'resolution': '480p', 'duration': duration}, [], 'Test', commercial=commercial)
    assert q.point == 80 * duration
    assert q.provider_cost_cny == Decimal('0.32') * duration
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: pytest.fail('Settlement must use saved quote'))
    assert PricingService.calculate_settlement(q.pricing_snapshot, {'requested_video_duration': 999, 'output_count': 99}).point == q.point


def test_a1_backend_payload_and_paid_id_roundtrip(monkeypatch):
    task = SimpleNamespace(model=SimpleNamespace(code=A1_MODEL_CODE, provider=SimpleNamespace(code='xiaojuzi')),
        task_type='image_to_video', prompt='字' * 5000, negative_prompt=None,
        params={'resolution':'480p', 'ratio':'9:16', 'duration':4, 'generate_audio':True},
        input_files=[{'role':'reference_image','public_url':'https://example.com/image.jpg'},
                     {'role':'reference_audio','public_url':'https://example.com/audio.mp3'}])
    payload = build_generation_provider_payload(task)
    assert payload['prompt'] == task.prompt and 'generate_audio' not in payload
    adapter, ctx = VideoFactory().get_model('xiaojuzi/' + A1_MODEL_CODE)
    assert isinstance(adapter, XiaojuziA1Video) and ctx.model_id == A1_MODEL_ID
    calls = []
    responses = iter([{'task_id':'a1-paid-1','status':'queued'},
        {'task_id':'a1-paid-1','status':'completed','metadata':{'url':'https://example.com/output.mp4'}}])
    def transport(method, url, **kw):
        calls.append((method, url, kw))
        return httpx.Response(200, json=next(responses))
    monkeypatch.setenv('XIAOJUZI_API_KEY', 'test-key')
    monkeypatch.setattr(httpx, 'request', transport)
    job = adapter.submit_job(VideoGenerateRequest.model_validate(payload), ctx)
    assert job.provider_task_id == 'a1-paid-1'
    params = calls[0][2]['json']
    assert params['model'] == A1_MODEL_ID and params['images'] == ['https://example.com/image.jpg']
    assert params['audios'] == ['https://example.com/audio.mp3']
    assert calls[0][2]['headers']['X-Xiaojuzi-Media-Contract'] == '1'
    assert not {'size','fps','aspect_ratio','response_format'}.intersection(params)
    result = adapter.poll_job(job.provider_task_id, job.provider_state, ctx)
    assert result.state == 'completed' and result.result['usage']['requested_video_duration'] == 4
    assert [call[0] for call in calls] == ['POST', 'GET']


@pytest.mark.parametrize('params', [
    {'resolution':'720p'}, {'ratio':'1:1'}, {'duration':3}, {'duration':31},
    {'videos':['https://example.com/ref.mp4']},
    {'images':[{'url':'https://example.com/ref.jpg','role':'first_frame'}]},
    {'images':[{'url':'https://example.com/ref.jpg'}] * 31},
    {'audios':['https://example.com/a.mp3'] * 11}, {'provider_options':{'model':'other'}},
    {'generate_audio':True}, {'fps':24}, {'negative_prompt':'x'},
])
def test_a1_rejects_unsupported_before_paid_submission(monkeypatch, params):
    monkeypatch.setattr(httpx, 'request', lambda *a, **kw: pytest.fail('Must not submit'))
    adapter, ctx = VideoFactory().get_model('xiaojuzi/' + A1_MODEL_CODE)
    with pytest.raises(BusinessException):
        adapter.submit_job(VideoGenerateRequest(model=A1_MODEL_CODE,prompt='Test',**params),ctx)


def test_a1_limits_and_exact_alias_do_not_capture_old_models():
    assert get_model_capabilities(A1_MODEL_CODE) == a1_capabilities()
    try:
        from applications.hidata_backend.hidata_common_backend.src.service.compatibility_generation_service import CompatibilityGenerationService
        normalize = lambda value: CompatibilityGenerationService.normalize_model(value, 'video', False)
    except ModuleNotFoundError:
        from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import CanvasGenerationService
        normalize = lambda value: CanvasGenerationService._normalize_model(value, 'video')
    assert normalize('seedance2--5') == A1_MODEL_CODE
    assert normalize('SD2.5') == 'xiaojuzi-seedance-2-5-c3'
    assert normalize('seedance2-5') != A1_MODEL_CODE
