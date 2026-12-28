"""Private Canvas uploads must reach Token6688 quotes as temporary access URLs."""
from decimal import Decimal
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.shared.providers import token6688_video as v
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException
PREFIX = 'token6688-stable-'

@pytest.fixture(autouse=True)
def prices(monkeypatch):
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, 'read_tariff', lambda *a: None)


@pytest.mark.parametrize('suffix', ['', '-fast', '-mini'])
@pytest.mark.parametrize('mode,roles', [
    ('first_frame', ['first_frame']),
    ('first_last_frame', ['first_frame', 'last_frame']),
    ('omni_reference', ['reference_image']),
    ('omni_reference', ['reference_image', 'reference_video', 'reference_audio']),
])
def test_deferred_private_material_urls_reach_supplier_quote(monkeypatch, suffix, mode, roles):
    from copy import deepcopy
    from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
    files = [{'id': i + 1, 'role': role, 'public_url': None,
              'storage_path': f'hidata_ai/users/4/inputs/{i}.png',
              'duration': 3 if role in {'reference_video', 'reference_audio'} else None}
             for i, role in enumerate(roles)]
    original = deepcopy(files)
    resolved = []
    def access(record):
        resolved.append(record.storage_path)
        assert record.public_url is None and record.storage_type == 'oss'
        return 'https://storage.example.test/' + record.storage_path + '?signed=temporary'
    monkeypatch.setattr(FileService, 'build_access_url', access)
    def estimate(provider, method, path, **kwargs):
        assert provider == v.STABLE_PROVIDER and method == 'POST' and path == '/v1/pricing-estimate'
        body = kwargs['json']
        assert body['params']['mode'] == {'first_frame': 'first-frame', 'first_last_frame': 'first-last', 'omni_reference': 'reference'}[mode]
        urls = body['params']['images'] + body['params']['videos'] + body['params']['audios']
        assert len(urls) == len(roles) and all(url.startswith('https://storage.example.test/') for url in urls)
        return {'channels': [{'lane': lane, 'effective_total_rmb': '2'} for lane in body['pinned_lane_ids']]}
    monkeypatch.setattr(v, 'call_for_provider', estimate)
    code = PREFIX + 'seedance-2-0' + suffix
    result = PricingService.calculate_quote(v.pricing(code),
        {'duration': 4.0, 'resolution': '480p', 'ratio': '16:9', 'generation_mode': mode},
        files, 'A blue cube moves slowly.', model_code=code)
    assert result.provider_cost_cny == Decimal('2') and result.sale_amount_cny == Decimal('3.2')
    assert resolved == [item['storage_path'] for item in files]
    assert files == original
    assert '?signed=' not in str(result.pricing_snapshot)


def test_existing_public_material_url_does_not_require_storage_lookup(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
    from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import quoted_config
    monkeypatch.setattr(FileService, 'build_access_url', lambda *_: pytest.fail('Legacy public URL already usable'))
    def estimate(provider, method, path, **kwargs):
        body = kwargs['json']
        assert body['params']['images'] == ['https://example.com/legacy.png']
        return {'channels': [{'lane': lane, 'effective_total_rmb': '2'} for lane in body['pinned_lane_ids']]}
    monkeypatch.setattr(v, 'call_for_provider', estimate)
    quoted_config(PREFIX + 'seedance-2-0', {}, {'generation_mode': 'omni_reference'},
                  [{'role': 'reference_image', 'public_url': 'https://example.com/legacy.png'}], 'Test', Decimal('7.2'))


@pytest.mark.parametrize('stored', [False, True])
def test_unresolvable_material_stops_before_supplier_request(monkeypatch, stored):
    from applications.hidata_backend.hidata_common_backend.src.service.files_service import FileService
    from applications.hidata_backend.hidata_common_backend.src.service.token6688_video_pricing import quoted_config
    monkeypatch.setattr(FileService, 'build_access_url', lambda *_: None)
    monkeypatch.setattr(v, 'call_for_provider', lambda *a, **k: pytest.fail('Invalid material must not reach supplier'))
    item = {'role': 'reference_image', 'public_url': None}
    if stored:
        item.update(storage_type='local', storage_path='local/fixture.png')
    with pytest.raises(BusinessException, match='HTTP/HTTPS'):
        quoted_config(PREFIX + 'seedance-2-0', {}, {'generation_mode': 'omni_reference'}, [item], 'Test', Decimal('7.2'))
