from decimal import Decimal
from math import ceil
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.xiaojuzi_models import (
    FULL_MODEL_CODE, FULL_SALE, MODEL_CODE, capabilities, full_capabilities, full_pricing, pricing,
)
from applications.hidata_backend.hidata_common_backend.src.config.jinchuan_models import pricing as fullcup_pricing
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import GENERATION_PRICING_POLICY, RUNTIME_MODEL_PRICING_CONFIGS
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import get_model_capabilities
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskInputFileSchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.service import module_pricing_service as tariffs
from applications.hidata_backend.hidata_common_backend.src.service.provider_job_lifecycle import provider_family
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def policy(monkeypatch):
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY))
    monkeypatch.setattr(tariffs, "read_tariff", lambda *args: None)


@pytest.mark.parametrize("resolution,price,points", [("480p", "4.8", 960), ("720p", "7.8", 1560)])
@pytest.mark.parametrize("duration", [5, 15, 30])
@pytest.mark.parametrize("references", [0, 30])
def test_original_per_call_quote_and_settlement(resolution, price, points, duration, references):
    quote = PricingService.calculate_quote(pricing_config=pricing(),
        params={"resolution": resolution, "duration": duration, "max_images": 99, "n": 99},
        input_files=[{"role": "reference_image"}] * references, prompt="Product",
        model_code=MODEL_CODE, model_type="video")
    assert quote.provider_cost_cny == Decimal(price)
    assert quote.sale_amount_cny == Decimal(price) * 2
    assert quote.point == points
    assert quote.pricing_snapshot["commercial"]["sale"]["multiplier"] == "2"
    # Duration, tokens, output count or future tariffs must not reprice a paid call.
    usage = {"usage": {"output_video_duration": 999, "output_count": 99, "total_tokens": 1000000}}
    settled = PricingService.calculate_settlement(quote.pricing_snapshot, usage)
    assert settled.point == points and settled.provider_cost_cny == Decimal(price)


def test_runtime_catalog_and_all_module_defaults_are_cost_times_two():
    assert RUNTIME_MODEL_PRICING_CONFIGS[MODEL_CODE] == pricing()
    for module in tariffs.MODULES:
        config, commercial = tariffs.commercial_context(module=module, model_code=MODEL_CODE, media_type="video", pricing_config=pricing())
        assert commercial["sale"] == {"mode": "multiplier", "multiplier": "2"}
        assert config == pricing()


def test_existing_tariffs_and_other_models_keep_their_rules(monkeypatch):
    custom = tariffs.ModuleTariff(revision=3, sale={"mode": "multiplier", "multiplier": "1.2"})
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: custom)
    _, commercial = tariffs.commercial_context(module="canvas", model_code=MODEL_CODE, media_type="video", pricing_config=pricing())
    assert commercial["revision"] == 3 and commercial["sale"]["multiplier"] == "1.2"
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: None)
    _, commercial = tariffs.commercial_context(module="canvas", model_code="doubao-seedance-2-5", media_type="video", pricing_config={})
    assert "sale" not in commercial


def test_invalid_resolution_and_default_price():
    with pytest.raises(BusinessException, match="分辨率"):
        PricingService.calculate_quote(pricing_config=pricing(), params={"resolution": "1080p"}, input_files=[], prompt="P", model_code=MODEL_CODE, model_type="video")
    quote = PricingService.calculate_quote(pricing_config=pricing(), params={}, input_files=[], prompt="P", model_code=MODEL_CODE, model_type="video")
    assert quote.point == 960


def test_snapshot_does_not_follow_catalog_price_changes(monkeypatch):
    config = pricing()
    quote = PricingService.calculate_quote(pricing_config=config, params={"resolution": "720p", "duration": 30}, input_files=[], prompt="P", model_code=MODEL_CODE, model_type="video")
    for rule in ("quote_rule", "settlement_rule"):
        config[rule]["price_per_call"]["720p"] = "100"
    monkeypatch.setattr(tariffs, "read_tariff", lambda *a: pytest.fail("Settlement must use snapshot"))
    assert PricingService.calculate_settlement(quote.pricing_snapshot, {}).point == 1560


def test_capability_preflight_blocks_unsupported_old_browser_video_requests():
    assert get_model_capabilities(MODEL_CODE) == capabilities()
    assert provider_family("image_to_video", "xiaojuzi") == "video"
    model = SimpleNamespace(code=MODEL_CODE, name="C3", model_type="video", input_types=["text", "image", "audio"], output_types=["video"], provider=SimpleNamespace(code="xiaojuzi"))
    inputs = [GenerateTaskInputFileSchema(file_id=1, role="reference_image"), GenerateTaskInputFileSchema(file_id=2, role="reference_audio")]
    GenerateService._validate_model_capabilities(model, "image_to_video", inputs)
    GenerateService._validate_model_capabilities(model, "text_to_video", [])
    for role in ["reference_video", "input_video", "first_frame", "last_frame"]:
        with pytest.raises(BusinessException):
            GenerateService._validate_model_capabilities(model, "video_to_video" if "video" in role else "image_to_video", [GenerateTaskInputFileSchema(file_id=1, role=role)])


def test_old_pricing_snapshots_still_settle():
    config = {"version": 1, "enabled": True, "currency": "CNY", "cost_basis": "list",
              "quote_rule": {"strategy": "fixed", "price": "1"}, "settlement_rule": {"strategy": "fixed", "price": "1"}}
    quote = PricingService.calculate_quote(pricing_config=config, params={}, input_files=[], prompt="P", commercial={"sale": {"mode": "multiplier", "multiplier": "2.5"}})
    assert PricingService.calculate_settlement(quote.pricing_snapshot, {}).point == 250


@pytest.mark.parametrize("resolution,price", [("480p", "0.28"), ("720p", "0.45"), ("1080p", "0.95")])
@pytest.mark.parametrize("duration", [4, 15, 30])
def test_full_route_is_cost_times_1_6_per_output_second(resolution, price, duration):
    quote = PricingService.calculate_quote(pricing_config=full_pricing(),
        params={"resolution": resolution, "duration": duration}, input_files=[], prompt="Product",
        model_code=FULL_MODEL_CODE, model_type="video")
    provider_cost = Decimal(price) * duration
    expected = provider_cost * Decimal("1.6")
    assert quote.provider_cost_cny == provider_cost and quote.sale_amount_cny == expected
    assert quote.point == ceil(expected * 100)
    settled = PricingService.calculate_settlement(
        quote.pricing_snapshot, {"requested_video_duration": duration, "output_count": 1}
    )
    assert settled.provider_cost_cny == provider_cost and settled.sale_amount_cny == expected
    assert settled.point == ceil(expected * 100)


def test_full_route_has_reference_capabilities_and_admin_sale_hook(monkeypatch):
    assert get_model_capabilities(FULL_MODEL_CODE) == full_capabilities()
    config, commercial = tariffs.commercial_context(
        module="canvas", model_code=FULL_MODEL_CODE, media_type="video", pricing_config=full_pricing()
    )
    assert commercial["sale"] == FULL_SALE
    assert config == full_pricing()
    custom = tariffs.ModuleTariff(revision=2, sale={"mode": "multiplier", "multiplier": "1.2"})
    monkeypatch.setattr(tariffs, "read_tariff", lambda *args: custom)
    effective, sale = tariffs.commercial_context(
        module="canvas", model_code=FULL_MODEL_CODE, media_type="video", pricing_config=full_pricing()
    )
    quote = PricingService.calculate_quote(effective, {"resolution": "720p", "duration": 4}, [], "P", commercial=sale)
    assert quote.point == 216


def test_canonical_seedance25_uses_exact_customer_rates():
    config, commercial = tariffs.commercial_context(
        module="canvas", model_code="jinchuan-seedance-2-5", media_type="video",
        pricing_config=fullcup_pricing("jinchuan-seedance-2-5"),
    )
    assert commercial["sale"] == {"mode": "multiplier", "multiplier": "1"}
    for resolution, rate in (("480p", "0.8"), ("720p", "1.2"), ("1080p", "1.9")):
        quote = PricingService.calculate_quote(
            pricing_config=config, params={"resolution": resolution, "duration": 5},
            input_files=[], prompt="Product", commercial=commercial,
        )
        assert quote.provider_cost_cny == quote.sale_amount_cny == Decimal(rate) * 5


def test_c3_queue_wait_does_not_shorten_administrator_timeout():
    from applications.hidata_backend.hidata_common_backend.src.config.provider_timeout import job_completion_timeout
    assert job_completion_timeout(MODEL_CODE, 2700) == 7200
    assert job_completion_timeout(MODEL_CODE, 9000) == 9000
    assert job_completion_timeout("doubao-seedance-2-5", 2700) == 2700


def test_backend_payload_preserves_full_prompt_and_c3_reference_roles():
    from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import build_generation_provider_payload
    from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
    from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
    from applications.hidata_aiend.src.provider.xiaojuzi.xiaojuzi_video import XiaojuziVideo
    task = SimpleNamespace(model=SimpleNamespace(code=MODEL_CODE, provider=SimpleNamespace(code="xiaojuzi")),
        task_type="image_to_video", prompt="字" * 5000, negative_prompt=None,
        params={"resolution": "720p", "ratio": "9:16", "duration": 30, "generate_audio": True},
        input_files=[{"role": "reference_image", "public_url": "https://example.com/image.jpg"},
                     {"role": "reference_audio", "public_url": "https://example.com/audio.mp3"}])
    payload = build_generation_provider_payload(task)
    assert payload["prompt"] == task.prompt
    assert "generate_audio" not in payload
    context = ProviderContext(provider_code="xiaojuzi", model_code=MODEL_CODE, model_id="vip-seedance-2.5-c3")
    params = XiaojuziVideo.build_params(VideoGenerateRequest.model_validate(payload), context)
    assert params["images"] == ["https://example.com/image.jpg"]
    assert params["audios"] == ["https://example.com/audio.mp3"]


@pytest.mark.parametrize("sale,expected", [
    ({"mode": "multiplier", "multiplier": "1.25"}, 975),
    ({"mode": "fixed", "unit_price_cny": "9", "billing_unit": "output"}, 900),
])
def test_admin_sale_changes_new_c3_quotes_but_preserves_accepted_tasks(monkeypatch, sale, expected):
    def quote():
        config, commercial = tariffs.commercial_context(module="canvas", model_code=MODEL_CODE, media_type="video", pricing_config=pricing())
        return PricingService.calculate_quote(pricing_config=config, params={"resolution": "720p", "duration": 30}, input_files=[], prompt="P", commercial=commercial)
    original = quote()
    assert original.point == 1560
    custom = tariffs.ModuleTariff(revision=2, sale=sale)
    monkeypatch.setattr(tariffs, "read_tariff", lambda module, code: custom if module == "canvas" else None)
    changed = quote()
    assert changed.point == expected
    assert PricingService.calculate_settlement(changed.pricing_snapshot, {"output_count": 1}).point == expected
    assert PricingService.calculate_settlement(original.pricing_snapshot, {"output_count": 1}).point == 1560


def test_admin_per_resolution_cost_override_is_accepted_and_snapshotted(monkeypatch):
    config = pricing()
    for phase in ("quote_rule", "settlement_rule"):
        config[phase]["price_per_call"].update({"480p": "5", "720p": "8"})
    PricingService._validate_model_pricing(config)
    custom = tariffs.ModuleTariff(revision=2, sale={"mode": "multiplier", "multiplier": "1"}, cost_config=config)
    monkeypatch.setattr(tariffs, "read_tariff", lambda *args: custom)
    effective, commercial = tariffs.commercial_context(module="canvas", model_code=MODEL_CODE, media_type="video", pricing_config=pricing())
    for resolution, points in [("480p", 500), ("720p", 800)]:
        q = PricingService.calculate_quote(pricing_config=effective, params={"resolution": resolution, "duration": 30}, input_files=[], prompt="P", commercial=commercial)
        assert q.point == points
        assert PricingService.calculate_settlement(q.pricing_snapshot, {"output_count": 1}).point == points


def test_admin_save_endpoint_round_trips_per_call_costs_and_rejects_stale_revision(monkeypatch):
    from contextlib import nullcontext
    import importlib
    from unittest.mock import MagicMock
    try:
        controller = importlib.import_module('applications.hidata_backend.hidata_manage_backend.src.controller.commercial_controller')
    except ModuleNotFoundError as exc:
        if not exc.name.startswith('applications.hidata_backend.hidata_manage_backend'):
            raise
        controller = importlib.import_module('applications.hidata_manage_backend.src.controller.commercial_controller')
    model = SimpleNamespace(code=MODEL_CODE, name='seedance2-5', model_type='video', pricing_config=pricing(), default_params={'resolution': '480p', 'duration': 5})
    models = MagicMock()
    models.select_for_update.return_value.only.return_value.filter.return_value.exclude.return_value.first.return_value = model
    stored = {}
    configs = MagicMock()
    configs.update_or_create.side_effect = lambda config_key, defaults: stored.update({config_key: tariffs.ModuleTariff.model_validate(defaults['config_value'])})
    read = lambda module, code: stored.get(tariffs.tariff_key(module, code))
    monkeypatch.setattr(controller, 'AiModel', SimpleNamespace(objects=models))
    monkeypatch.setattr(controller, 'SystemConfig', SimpleNamespace(objects=configs))
    monkeypatch.setattr(controller.transaction, 'atomic', nullcontext)
    monkeypatch.setattr(controller, 'read_tariff', read)
    monkeypatch.setattr(tariffs, 'read_tariff', read)
    audit = MagicMock()
    monkeypatch.setattr(controller, 'audit', audit)
    config = pricing()
    for phase in ('quote_rule', 'settlement_rule'):
        config[phase]['price_per_call']['480p'] = '5'
    body = tariffs.ModuleTariff(revision=0, sale={'mode': 'multiplier', 'multiplier': '1.2'}, cost_config=config)
    from inspect import unwrap
    save = unwrap(controller.save_pricing)
    save('canvas', MODEL_CODE, body, SimpleNamespace(user_id=1))
    item = controller.pricing_item(model, 'canvas')
    assert item['revision'] == 1 and item['has_cost_override']
    assert item['sample']['points'] == 600
    assert Decimal(item['sample']['cost_cny']) == Decimal('5')
    assert item['cost_config']['quote_rule']['price_per_call']['720p'] == '7.8'
    assert audit.call_count == 1
    with pytest.raises(BusinessException, match='其他管理员'):
        save('canvas', MODEL_CODE, body, SimpleNamespace(user_id=1))
    assert configs.update_or_create.call_count == 1


def test_c3_authenticated_video_bytes_reach_storage_and_large_checkpoint(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
    from applications.hidata_backend.hidata_common_backend.src.service import provider_result_checkpoint as checkpoint
    result = {'provider_name': 'xiaojuzi', 'model': 'vip-seedance-2.5-c3', 'provider_task_id': 'paid-1',
              'videos': [{'b64_json': 'YQ==' * 150000, 'mime_type': 'video/mp4'}], 'usage': {'output_count': 1}}
    blobs = {}
    monkeypatch.setattr(checkpoint, '_put_blob', lambda key, raw: blobs.update({key: raw}))
    monkeypatch.setattr(checkpoint, '_get_blob', lambda key, size: blobs[key])
    compact = checkpoint.compact_provider_result(result, user_id=1, task_id=2)
    assert checkpoint.MARKER in compact and 'videos' not in compact
    restored = checkpoint.restore_provider_result(compact, user_id=1, task_id=2)
    assert restored == result
    monkeypatch.setattr(GenerationMapper, 'set_provider_task_id', lambda **kw: 1)
    monkeypatch.setattr(GenerateService, '_create_file_output', lambda **kw: kw)
    task = SimpleNamespace(id=2, task_type='text_to_video', model=SimpleNamespace(code=MODEL_CODE), params={'duration': 5}, input_files=[])
    files = []
    summary = GenerateService._save_aiend_outputs(task, restored, files)
    assert len(files) == summary['output_count'] == 1
    assert files[0]['source_url'] is None
    assert files[0]['base64_content'] == result['videos'][0]['b64_json']
    assert 'b64_json' not in files[0]['metadata']
