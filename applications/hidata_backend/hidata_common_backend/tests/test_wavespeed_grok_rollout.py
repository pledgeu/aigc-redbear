from copy import deepcopy
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import (
    GENERATION_PRICING_POLICY,
    RUNTIME_MODEL_PRICING_CONFIGS,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (
    AiMapper,
)
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
    GlobalPricingPolicySchema,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    model_access_service as access,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    wavespeed_grok_catalog as rollout,
)
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import (
    AiService,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (
    GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import (
    apply_model_parameter_constraints,
)
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import (
    PricingService,
)
from applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service import (
    tariff_key,
)
from applications.hidata_backend.hidata_common_backend.src.service.wavespeed_grok_preflight import (
    validate_wavespeed_grok_request,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.fixture
def catalog(monkeypatch):
    provider = SimpleNamespace(id=2, code="wavespeed", status=1)
    models = {}
    for code, (source_code, _, _) in rollout.VARIANTS.items():
        models[source_code] = SimpleNamespace(
            code=source_code,
            model_type="video" if "video" in code else "image",
            output_types=["video" if "video" in code else "image"],
            pricing_config=deepcopy(RUNTIME_MODEL_PRICING_CONFIGS[source_code]),
        )
    configs = {
        tariff_key("canvas", "grok-image-quality"): SimpleNamespace(
            config_key=tariff_key("canvas", "grok-image-quality"),
            status=1,
            config_value={
                "revision": 17,
                "sale": {"mode": "fixed", "unit_price_cny": "1.23"},
            },
        )
    }
    callbacks = []
    writes = []

    class Rows(list):
        def first(self):
            return next(iter(self), None)

        def update(self, **values):
            for row in self:
                row.__dict__.update(values)

    class Models:
        def get(self, code):
            return models[code]

        def filter(self, code):
            return Rows([models[code]] if code in models else [])

        def values_list(self, *args, **kwargs):
            return list(models)

        def update_or_create(self, code, defaults):
            writes.append(code)
            models[code] = SimpleNamespace(
                code=code, provider_id=provider.id, **deepcopy(defaults)
            )

    class Configs:
        def filter(self, **filters):
            return Rows(
                [
                    r
                    for key, r in configs.items()
                    if ("config_key" not in filters or key == filters["config_key"])
                    and (
                        "config_key__startswith" not in filters
                        or key.startswith(filters["config_key__startswith"])
                    )
                    and ("status" not in filters or r.status == filters["status"])
                ]
            )

        def update_or_create(self, config_key, defaults):
            writes.append(config_key)
            configs[config_key] = SimpleNamespace(
                config_key=config_key, **deepcopy(defaults)
            )

    monkeypatch.setattr(
        rollout.AiProvider, "objects", SimpleNamespace(get=lambda **kw: provider)
    )
    monkeypatch.setattr(
        rollout.User,
        "objects",
        SimpleNamespace(
            filter=lambda **kw: SimpleNamespace(
                values=lambda *a: [{"id": 155, "account": "sfba"}]
            )
        ),
    )
    monkeypatch.setattr(rollout.AiModel, "objects", Models())
    monkeypatch.setattr(rollout.SystemConfig, "objects", Configs())
    monkeypatch.setattr(rollout.transaction, "on_commit", callbacks.append)
    monkeypatch.setattr(access, "read_provider_policy", lambda *a: None)
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", models.get)
    return SimpleNamespace(
        models=models, configs=configs, callbacks=callbacks, writes=writes
    )


def test_preview_does_not_write_and_missing_test_is_skipped(catalog):
    report = rollout.register_wavespeed_grok.__wrapped__()
    assert report["hidden_accounts"] == ["sfba"]
    assert report["missing_accounts_skipped"] == ["test"]
    assert not report["applied"] and not catalog.writes and not catalog.callbacks


def test_registration_copies_prices_tariff_and_hides_only_specified_existing_users(
    catalog, monkeypatch
):
    before = deepcopy(catalog.models["grok-image"].pricing_config)
    rollout.register_wavespeed_grok.__wrapped__(apply=True)
    rollout.register_wavespeed_grok.__wrapped__(apply=True)
    assert catalog.models["grok-image"].pricing_config == before
    assert len(catalog.models) == 6
    assert catalog.models["ws-grok-video"].default_params["duration"] == 6
    assert "size" not in catalog.models["ws-grok-image"].default_params
    assert (
        catalog.configs[tariff_key("canvas", "ws-grok-image-quality")].config_value
        == catalog.configs[tariff_key("canvas", "grok-image-quality")].config_value
    )
    assert catalog.callbacks == [AiService.clear_catalog_cache] * 2
    assert set(access.catalog_excluded_codes(155)) == set(rollout.VARIANTS)
    assert access.catalog_excluded_codes(900) == []
    monkeypatch.setattr(AiService, "_validate_active_user", lambda _: None)
    monkeypatch.setattr(GenerateService, "_validate_active_user", lambda _: None)
    for code in rollout.VARIANTS:
        assert access.select_generation_model(900, code).code == code
        with pytest.raises(BusinessException) as error:
            access.select_generation_model(155, code)
        assert error.value.status_code == 403
        with pytest.raises(BusinessException) as error:
            AiService.get_enabled_model_by_code(155, code)
        assert error.value.status_code == 403
        # Both quote and create share this preflight, before any points or task writes.
        with pytest.raises(BusinessException) as error:
            GenerateService._prepare_generation_request(
                155, SimpleNamespace(model_code=code)
            )
        assert error.value.status_code == 403


@pytest.mark.parametrize(
    "code,params,usage",
    [
        ("ws-grok-image", {"max_images": 1}, {"output_count": 1}),
        ("ws-grok-image-quality", {"size": "1k", "max_images": 4}, {"output_count": 3}),
        ("ws-grok-image-quality", {"size": "2k", "max_images": 1}, {"output_count": 1}),
        (
            "ws-grok-video",
            {"resolution": "480p", "duration": 6},
            {"usage": {"output_video_duration": 6}},
        ),
        (
            "ws-grok-video",
            {"resolution": "720p", "duration": 10},
            {"usage": {"output_video_duration": 10}},
        ),
    ],
)
def test_quote_and_settlement_match_current_canvas_including_tariff(
    catalog, monkeypatch, code, params, usage
):
    monkeypatch.setattr(
        PricingService,
        "_load_global_policy",
        lambda: GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY),
    )
    rollout.register_wavespeed_grok.__wrapped__(apply=True)
    source = catalog.models[rollout.VARIANTS[code][0]]
    variant = catalog.models[code]

    def calculate(model):
        return PricingService.calculate_quote(
            model_code=model.code,
            model_type=model.model_type,
            pricing_config=model.pricing_config,
            params=params,
            input_files=[],
            prompt="snow",
        )

    original, added = calculate(source), calculate(variant)
    assert original.point == added.point > 0
    assert (
        PricingService.calculate_settlement(original.pricing_snapshot, usage).point
        == PricingService.calculate_settlement(added.pricing_snapshot, usage).point
    )


@pytest.mark.parametrize(
    "code,params,inputs",
    [
        ("ws-grok-video", {"duration": 5}, []),
        ("ws-grok-video", {"resolution": "1080p"}, []),
        ("ws-grok-video", {"duration": 6}, [{"role": "last_frame"}]),
        ("ws-grok-video", {}, [{"role": "first_frame"}, {"role": "reference_image"}]),
        ("ws-grok-image", {"size": "2k"}, []),
        ("ws-grok-image", {"max_images": 2}, []),
        ("ws-grok-image-quality", {"max_images": 5}, []),
        ("ws-grok-image-quality", {"max_images": 1.5}, []),
        ("ws-grok-image-quality", {"provider_options": {"model": "other"}}, []),
    ],
)
def test_invalid_billable_options_are_rejected_before_quote(code, params, inputs):
    with pytest.raises(BusinessException):
        validate_wavespeed_grok_request(code, params, inputs)


@pytest.mark.parametrize(
    "code,task_type,inputs",
    [
        ("ws-grok-image", "image_to_image", [{"role": "reference_image"}]),
        ("ws-grok-video", "image_to_video", [{"role": "first_frame"}]),
        ("ws-grok-video", "image_to_video", [{"role": "reference_image"}]),
    ],
)
def test_reference_requests_do_not_forward_unsupported_ratio(code, task_type, inputs):
    assert "ratio" not in apply_model_parameter_constraints(
        code, task_type, {"ratio": "16:9"}, inputs
    )
