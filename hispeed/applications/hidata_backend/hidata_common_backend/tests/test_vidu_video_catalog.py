from decimal import Decimal
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)
from applications.hidata_backend.hidata_common_backend.src.config.runtime_model_pricing import (
    GENERATION_PRICING_POLICY,
    RUNTIME_MODEL_PRICING_CONFIGS,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import (
    GlobalPricingPolicySchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (
    GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import (
    PricingService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.mark.parametrize(
    ("suffix", "roles", "valid"),
    [
        ("i2v", ["first_frame"], True),
        ("i2v", ["first_frame", "last_frame"], False),
        ("first-last", ["first_frame"], False),
        ("first-last", ["last_frame", "first_frame"], True),
        ("first-last", ["reference_image", "reference_image"], False),
    ],
)
def test_frame_models_check_roles_before_generation(suffix, roles, valid):
    model = SimpleNamespace(code=f"vidu-q3-pro-{suffix}", name="Vidu")
    files = [SimpleNamespace(role=role) for role in roles]
    if valid:
        GenerateService._validate_model_capabilities(model, "image_to_video", files)
    else:
        with pytest.raises(BusinessException):
            GenerateService._validate_model_capabilities(model, "image_to_video", files)


@pytest.mark.parametrize(
    ("tier", "resolution", "rate"),
    [
        ("pro", "540p", "0.3125"),
        ("pro", "720p", "0.78125"),
        ("pro", "1080p", "0.9375"),
        ("turbo", "540p", "0.25"),
        ("turbo", "720p", "0.375"),
        ("turbo", "1080p", "0.4375"),
    ],
)
def test_seconds_quoted_and_settled_from_provider_usage(
    monkeypatch, tier, resolution, rate
):
    policy = GlobalPricingPolicySchema.model_validate(GENERATION_PRICING_POLICY)
    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: policy)
    quote = PricingService.calculate_quote(
        pricing_config=RUNTIME_MODEL_PRICING_CONFIGS[f"vidu-q3-{tier}-i2v"],
        params={"resolution": resolution, "duration": 5},
        input_files=[{"role": "first_frame"}],
        prompt="Pan slowly",
        commercial={},
    )
    settled = PricingService.calculate_settlement(
        quote.pricing_snapshot, {"usage": {"output_video_duration": 4}}
    )
    assert quote.provider_cost == Decimal(rate) * 5
    assert settled.provider_cost == Decimal(rate) * 4
