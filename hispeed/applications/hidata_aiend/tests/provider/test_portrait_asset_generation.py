import pytest
from pydantic import ValidationError
from applications.hidata_aiend.src.utils.exception import BusinessException

from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0 import (
    HsfzSeedance20,
)
from applications.hidata_aiend.src.provider.moma.mm_video.mm_seedance_2_0 import (
    MmSeedance20,
)
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_seedance_2_0 import (
    OasSeedance20,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest

ASSET_URI = "asset://asset-20260821080000-abcde"


@pytest.mark.parametrize(
    ("handler", "provider_code", "model_id"),
    [
        (HsfzSeedance20, "huoshanfangzhou", "doubao-seedance-2-0"),
        (OasSeedance20, "oasis", "doubao-seedance-2"),
        (MmSeedance20, "moma", "doubao-seedance-2-0-provider-id"),
    ],
)
def test_each_seedance_provider_forwards_authorized_portrait_asset(
    handler: type,
    provider_code: str,
    model_id: str,
) -> None:
    request = VideoGenerateRequest(
        model=handler.model_code,
        prompt="让已授权人物向镜头挥手",
        images=[{"url": ASSET_URI, "role": "reference_image"}],
        resolution="720p",
        duration=5,
    )
    context = ProviderContext(
        provider_code=provider_code,
        model_code=handler.model_code,
        model_id=model_id,
    )

    builder = handler.build_native_params if handler is OasSeedance20 else handler.build_params
    params = builder(request, context)

    assert params["content"][1] == {
        "type": "image_url",
        "image_url": {"url": ASSET_URI},
        "role": "reference_image",
    }


@pytest.mark.parametrize("role", ["first_frame", "last_frame"])
def test_authorized_portrait_asset_cannot_be_used_as_frame(role: str) -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance20.model_code, prompt="错误角色测试",
        images=[{"url": ASSET_URI, "role": role}],
    )
    context = ProviderContext(provider_code="huoshanfangzhou", model_code=HsfzSeedance20.model_code, model_id="doubao-seedance-2-0")
    with pytest.raises(BusinessException, match="方舟人像资产只能作为全能参考图使用"):
        HsfzSeedance20.build_params(request, context)


@pytest.mark.parametrize(
    "invalid_uri",
    [
        "asset://",
        "asset://not-an-asset-id",
        "asset://asset id",
        "asset://asset-../secret",
    ],
)
def test_authorized_portrait_asset_uri_must_be_strict(invalid_uri: str) -> None:
    with pytest.raises(ValidationError, match="asset"):
        VideoGenerateRequest(
            model=HsfzSeedance20.model_code,
            prompt="错误资产地址测试",
            images=[{"url": invalid_uri, "role": "reference_image"}],
        )


def test_regular_https_reference_image_contract_is_unchanged() -> None:
    request = VideoGenerateRequest(
        model=HsfzSeedance20.model_code,
        prompt="普通参考图兼容性测试",
        images=[
            {
                "url": "https://example.com/reference.png",
                "role": "reference_image",
            }
        ],
    )
    context = ProviderContext(
        provider_code="huoshanfangzhou",
        model_code=HsfzSeedance20.model_code,
        model_id="doubao-seedance-2-0",
    )

    params = HsfzSeedance20.build_params(request, context)

    assert params["content"][1]["image_url"]["url"] == (
        "https://example.com/reference.png"
    )
