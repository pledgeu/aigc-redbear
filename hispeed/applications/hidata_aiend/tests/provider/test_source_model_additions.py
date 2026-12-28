import pytest

from applications.hidata_aiend.src.factory.model_registry import ModelRegistry
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_image.hsfz_seedream_5_0_pro import (
    HsfzSeedream50Pro,
)
from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_image import WsImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


def test_seedream_pro_reference_payload_does_not_inherit_lite_multigeneration():
    request = ImageGenerateRequest(
        model="huoshanfangzhou/doubao-seedream-5-0-pro",
        prompt="产品摄影",
        images=["https://example.com/owned.png"],
        size="4k",
        provider_options={"optimize_prompt_options": {"mode": "standard"}},
    )
    context = ProviderContext(
        provider_code="huoshanfangzhou",
        model_code=HsfzSeedream50Pro.model_code,
        model_id="configured-pro",
    )
    params = HsfzSeedream50Pro.build_params(request, context)
    assert params["size"] == "4K"
    assert params["image"] == request.images[0]
    assert "sequential_image_generation" not in params
    assert params["model"] == "configured-pro"
    with pytest.raises(BusinessException):
        HsfzSeedream50Pro.build_params(request.model_copy(update={"seed": 1}), context)
    with pytest.raises(BusinessException):
        HsfzSeedream50Pro.build_params(
            request.model_copy(update={"max_images": 2}), context
        )
    with pytest.raises(BusinessException):
        HsfzSeedream50Pro.build_params(
            request.model_copy(
                update={"provider_options": {"tools": [{"type": "web_search"}]}}
            ),
            context,
        )


@pytest.mark.parametrize("edit", [False, True])
def test_image25_has_own_quality_format_and_reference_contract(edit):
    code = "gpt-image-2-5-image-edit" if edit else "gpt-image-2-5-text-to-image"
    context = ProviderContext(
        provider_code="wavespeed", model_code=code, model_id="configured25"
    )
    request = ImageGenerateRequest(
        model=f"wavespeed/{code}",
        prompt="产品摄影",
        ratio="2:1",
        output_format="webp",
        images=["https://example.com/owned.png"] if edit else [],
    )
    params = WsImage._build_request_params(request, context)
    assert params["quality"] == "medium"
    assert params["output_format"] == "webp"
    assert params["aspect_ratio"] == "2:1"
    assert bool(params.get("images")) is edit
    with pytest.raises(BusinessException):
        WsImage._build_request_params(
            request.model_copy(update={"quality": "high"}), context
        )
    wrong_images = [] if edit else ["https://example.com/not-accepted.png"]
    with pytest.raises(BusinessException):
        WsImage._build_request_params(
            request.model_copy(update={"images": wrong_images}), context
        )


@pytest.mark.parametrize(
    "reference",
    [
        "huoshanfangzhou/doubao-seedream-5-0-pro",
        "wavespeed/gpt-image-2-5-text-to-image",
        "wavespeed/gpt-image-2-5-image-edit",
        "alibailian/wan3-0-video",
    ],
)
def test_models_resolve_only_configured_environment_ids(reference):
    mode = "video" if reference.startswith("alibailian/") else "image"
    model = ModelRegistry().resolve(mode, reference)
    assert model.model_env
    assert model.model_ref == reference
