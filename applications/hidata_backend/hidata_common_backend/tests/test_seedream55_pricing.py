from decimal import Decimal

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities, filter_model_parameters
from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import job_submit_read_timeout
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY, RUNTIME_MODEL_PRICING_CONFIGS, resolve_runtime_model_pricing_config
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService

CODE = 'doubao-seedream-5-5'


@pytest.mark.parametrize('size,cost', [('1k', '0.13'), ('1.5k', '0.13'), ('2k', '0.23')])
@pytest.mark.parametrize('references', [0, 1, 2, 10])
@pytest.mark.parametrize('multiplier', ['2', '2.5'])
def test_quote_and_settlement_follow_existing_platform_tariff(monkeypatch, size, cost, references, multiplier):
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    quoted = PricingService.calculate_quote(
        pricing_config=RUNTIME_MODEL_PRICING_CONFIGS[CODE],
        params={'size': size, 'max_images': 1}, prompt='test',
        input_files=[{'role': 'reference_image'}] * references,
        commercial={'sale': {'mode': 'multiplier', 'multiplier': multiplier}},
    )
    expected = ((Decimal(cost) + Decimal('0.05') * references) * Decimal(multiplier) * 100).to_integral_value(rounding='ROUND_CEILING')
    assert quoted.point == int(expected)
    settled = PricingService.calculate_settlement(quoted.pricing_snapshot, {'output_count': 1, 'usage': {'generated_images': 1, 'input_images': references}})
    assert settled.point == quoted.point


def test_existing_admin_price_is_preserved():
    configured = {'enabled': False, 'admin_override': True}
    assert resolve_runtime_model_pricing_config(CODE, configured) == configured


def test_capabilities_and_timeout_preserve_existing_models():
    caps = get_model_capabilities(CODE)
    assert caps['modes'] == ['text_to_image', 'image_edit']
    assert caps['resolutions'] == ['1k', '1.5k', '2k']
    assert caps['max_reference_images'] == 10
    assert 'provider_options' in caps['parameters']
    assert job_submit_read_timeout(CODE) == 630
    assert job_submit_read_timeout('huoshanfangzhou/' + CODE) == 630
    assert job_submit_read_timeout('doubao-seedream-5-0-pro') == 630
    assert job_submit_read_timeout('unknown') == 75


@pytest.mark.parametrize('code,size,refs', [
    ('doubao-seedream-5-0-lite', '2k', 0),
    ('doubao-seedream-5-0-pro', '2k', 1),
    (CODE, '1k', 0), (CODE, '1.5k', 1), (CODE, '2k', 2),
])
def test_old_and_new_browser_requests_keep_generation_contract(monkeypatch, code, size, refs):
    from types import SimpleNamespace
    from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema
    from applications.hidata_backend.hidata_common_backend.src.service import generation_provider_payload as payload_module
    from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
    request = GenerateTaskCreateSchema.model_validate({
        'model_code': code, 'task_type': 'image_to_image' if refs else 'text_to_image',
        'prompt': 'A teapot', 'params': {'resolution': size, 'ratio': '1:1', 'max_images': 1,
        **({'provider_options': {'background': 'transparent'}} if code == CODE else {})},
        'input_files': [{'file_id': index + 1, 'role': 'reference_image'} for index in range(refs)],
    })
    if hasattr(payload_module, 'snapshots_with_access_urls'):
        monkeypatch.setattr(payload_module, 'snapshots_with_access_urls', lambda snapshots, **kwargs: snapshots)
    task = SimpleNamespace(model=SimpleNamespace(code=code, provider=SimpleNamespace(code='huoshanfangzhou')),
                           params=request.params, task_type=request.task_type, prompt=request.prompt,
                           negative_prompt=None, input_files=[{'role':'reference_image', 'public_url':f'https://example.com/{i}.png'} for i in range(refs)])
    payload = payload_module.build_generation_provider_payload(task)
    parsed = ImageGenerateRequest.model_validate(payload)
    assert parsed.model == code and parsed.size == size and len(parsed.images) == refs
    if code == CODE:
        assert parsed.provider_options == {'background': 'transparent'}
