"""HappyWan's selected lane, input limits and reference-video retail quote."""
from decimal import Decimal
import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.shared.providers import token6688_video as video
from applications.hidata_backend.shared.providers.token6688 import Token6688Error
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema

CODE = 'token6688-stable-happywan'
LANE = 'happywan@ZQI:noface'
URL = 'https://example.com/qa.mp4'


@pytest.mark.parametrize('duration', range(5, 46))
@pytest.mark.parametrize('resolution', ['480p', '720p', '1080p'])
@pytest.mark.parametrize('ratio', ['16:9', '21:9'])
def test_all_selected_output_parameters(duration, resolution, ratio):
    params = video.build_body(CODE, dict(duration=duration, resolution=resolution, ratio=ratio))['params']
    assert params['duration'] == duration
    assert params['lane_ids'] == [LANE]
    assert 'generate_audio' not in params


@pytest.mark.parametrize('params', [
    {'duration': 4}, {'duration': 46}, {'duration': 5.5}, {'duration': True},
    {'ratio': '9:16'}, {'ratio': '1:1'}, {'resolution': '4k'},
    {'generation_mode': 'video_edit'}, {'generation_mode': 'video_extend'},
    {'images': [{'url': URL, 'role': 'first_frame'}]},
    {'images': [{'url': URL}] * 41}, {'audios': [URL], 'provider_options': {'audios_durations': [3]}},
    {'videos': [URL] * 11, 'provider_options': {'videos_durations': [2] * 11}},
    {'videos': [URL]}, {'videos': [URL], 'provider_options': {'videos_durations': [1.9]}},
    {'videos': [URL], 'provider_options': {'videos_durations': [45.1]}},
    {'videos': [URL] * 2, 'provider_options': {'videos_durations': [23, 23]}},
    {'images': [{'url': URL}] * 40, 'videos': [URL] * 10, 'audios': [URL],
     'provider_options': {'videos_durations': [2] * 10, 'audios_durations': [2]}},
])
def test_unsupported_input_is_rejected_before_submit(params):
    with pytest.raises(Token6688Error):
        video.build_body(CODE, params)


def test_separate_video_audio_budgets_and_total_material_limit():
    params = video.build_body(CODE, {'images': [{'url': URL}] * 30,
        'videos': [URL] * 10, 'audios': [URL] * 10,
        'provider_options': {'videos_durations': [4.5] * 10, 'audios_durations': [4.5] * 10}})['params']
    assert params['mode'] == 'reference'
    assert params['video_total_duration_sec'] == params['audio_total_duration_sec'] == 45
    assert len(params['images']) + len(params['videos']) + len(params['audios']) == 50


@pytest.mark.parametrize('resolution,base', [('480p', '1.365525'), ('720p', '2.73105'), ('1080p', '5.4621')])
@pytest.mark.parametrize('with_video', [False, True])
def test_live_contract_cost_and_1_6_retail_snapshot(monkeypatch, resolution, base, with_video):
    cost = Decimal(base) * (2 if with_video else 1)
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *args: None)
    def estimate(provider, method, path, **kwargs):
        assert provider == video.STABLE_PROVIDER
        assert path == '/v1/pricing-estimate'
        body = kwargs['json']
        assert body['pinned_lane_ids'] == [LANE]
        assert bool(body['params']['videos']) == with_video
        if with_video:
            assert body['params']['video_total_duration_sec'] == 3
        return {'channels': [{'lane': LANE, 'effective_total_rmb': str(cost)}]}
    monkeypatch.setattr(video, 'call_for_provider', estimate)
    files = [{'public_url': URL, 'role': 'reference_video', 'duration': 3}] if with_video else []
    result = PricingService.calculate_quote(video.pricing(CODE), {'duration': 5, 'resolution': resolution},
        files, 'Paper boat.', model_code=CODE)
    assert result.provider_cost_cny == cost
    assert result.sale_amount_cny == cost * Decimal('1.6')
    settled = PricingService.calculate_settlement(result.pricing_snapshot,
        {'provider_cost_cny': str(cost), 'provider_channel_id': LANE})
    assert settled.sale_amount_cny == result.sale_amount_cny
    assert settled.provider_cost_cny == cost
