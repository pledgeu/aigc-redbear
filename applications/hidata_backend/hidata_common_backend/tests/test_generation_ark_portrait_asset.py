from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()


from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_0 import (  # noqa: E402
    HsfzSeedance20,
)
from applications.hidata_aiend.src.provider.huoshanfangzhou.hsfz_video.hsfz_seedance_2_5 import (  # noqa: E402
    HsfzSeedance25,
)
from applications.hidata_aiend.src.provider.moma.mm_video.mm_seedance_2_0 import (  # noqa: E402
    MmSeedance20,
)
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_seedance_2_0 import (  # noqa: E402
    OasSeedance20,
)
from applications.hidata_aiend.src.schema.provider_schema import (  # noqa: E402
    ProviderContext,
)
from applications.hidata_aiend.src.schema.video_schema import (  # noqa: E402
    VideoGenerateRequest,
)
from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import (  # noqa: E402
    get_model_capabilities,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (  # noqa: E402
    AiMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.ark_portrait_asset_mapper import (  # noqa: E402
    ArkPortraitAssetMapper,
)
from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import (  # noqa: E402
    GenerateTaskCreateSchema,
    GenerateTaskInputFileSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_policy import (  # noqa: E402
    GENERATION_TASK_RULES,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_provider_payload import (  # noqa: E402
    build_generation_provider_payload,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_service import (  # noqa: E402
    GenerateService,
)
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import (  # noqa: E402
    PricingService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
)


@pytest.fixture(autouse=True)
def explicit_model_policy_fixture(monkeypatch):
    # These tests cover owned portrait inputs and provider parameters. Model ACL
    # and routing have their own suite; never read live policy during this one.
    from applications.hidata_backend.hidata_common_backend.src.service import (
        model_access_service,
    )

    monkeypatch.setattr(
        model_access_service,
        "read_access",
        lambda code: model_access_service.ModelAccess(),
    )
    monkeypatch.setattr(
        model_access_service, "read_provider_policy", lambda family="seedance2.0": None
    )


def build_model(code: str = "doubao-seedance-2-0"):
    return SimpleNamespace(
        code=code,
        name="Seedance 2.0",
        input_types=["image", "video"],
    )


def build_portrait_asset(*, record_id: int = 501, asset_id: str | None = None):
    return SimpleNamespace(
        id=record_id,
        source_file_id=101,
        source_file=SimpleNamespace(
            mime_type="image/jpeg",
            file_ext=".jpg",
            file_size=1024,
        ),
        asset_id=asset_id or "asset-20260821080000-abcde",
    )


def build_task_input(record_id: int = 501) -> GenerateTaskInputFileSchema:
    return GenerateTaskInputFileSchema(
        ark_portrait_asset_id=record_id,
        role="reference_image",
    )


def test_input_schema_requires_exactly_one_source_identifier() -> None:
    with pytest.raises(ValidationError, match="必须且只能填写一个"):
        GenerateTaskInputFileSchema(role="reference_image")

    with pytest.raises(ValidationError, match="必须且只能填写一个"):
        GenerateTaskInputFileSchema(
            file_id=101,
            ark_portrait_asset_id=501,
            role="reference_image",
        )


def test_input_schema_restricts_portrait_asset_to_image_roles() -> None:
    for role in ("reference_image", "first_frame", "last_frame"):
        assert GenerateTaskInputFileSchema(ark_portrait_asset_id=501, role=role).role == role
    with pytest.raises(ValidationError, match="只能作为参考图"):
        GenerateTaskInputFileSchema(
            ark_portrait_asset_id=501,
            role="input_video",
        )


def test_request_schema_rejects_duplicate_portrait_asset() -> None:
    with pytest.raises(ValidationError, match="输入素材不能重复"):
        GenerateTaskCreateSchema(
            model_code="doubao-seedance-2-0",
            task_type="image_to_video",
            prompt="让人物挥手",
            input_files=[build_task_input(), build_task_input()],
        )


def test_active_owned_portrait_asset_builds_trusted_snapshot(monkeypatch) -> None:
    asset = build_portrait_asset()
    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        lambda user_id, record_ids, provider_code: [asset],
    )

    input_pairs = GenerateService._validate_input_files(
        user_id=42,
        input_files=[build_task_input()],
        rule=GENERATION_TASK_RULES["image_to_video"],
        model=build_model(),
        task_type="image_to_video",
    )
    snapshots = GenerateService._build_input_file_snapshots(input_pairs)

    assert snapshots == [
        {
            "id": 101,
            "ark_portrait_asset_id": 501,
            "role": "reference_image",
            "file_type": "image",
            "mime_type": "image/jpeg",
            "file_ext": ".jpg",
            "file_size": 1024,
            "duration": None,
            "public_url": "asset://asset-20260821080000-abcde",
        }
    ]


def test_portrait_asset_must_be_owned_active_and_available(monkeypatch) -> None:
    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        lambda user_id, record_ids, provider_code: [],
    )

    with pytest.raises(BusinessException, match="不存在、无权访问或尚未可用"):
        GenerateService._validate_input_files(
            user_id=42,
            input_files=[build_task_input()],
            rule=GENERATION_TASK_RULES["image_to_video"],
            model=build_model(),
            task_type="image_to_video",
        )


def test_portrait_asset_rejects_unsupported_model(monkeypatch) -> None:
    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        lambda user_id, record_ids, provider_code: pytest.fail("不应查询素材"),
    )

    with pytest.raises(BusinessException, match="当前模型不支持"):
        GenerateService._validate_input_files(
            user_id=42,
            input_files=[build_task_input()],
            rule=GENERATION_TASK_RULES["image_to_video"],
            model=build_model("minimax-h3"),
            task_type="image_to_video",
        )


@pytest.mark.parametrize(
    ("model_code", "expected_provider_code"),
    [
        ("doubao-seedance-2-0", "volcengine"),
        ("doubao-seedance-2-5", "volcengine"),
        ("moma-seedance-2-0", "ecloud"),
        ("oasis-seedance-2-0", "oasis"),
    ],
)
def test_portrait_asset_query_matches_generation_provider(
    monkeypatch,
    model_code: str,
    expected_provider_code: str,
) -> None:
    asset = build_portrait_asset()
    query_arguments = None

    def get_user_active_assets(user_id, record_ids, provider_code):
        nonlocal query_arguments
        query_arguments = (user_id, record_ids, provider_code)
        return [asset]

    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        get_user_active_assets,
    )

    GenerateService._validate_input_files(
        user_id=42,
        input_files=[build_task_input()],
        rule=GENERATION_TASK_RULES["image_to_video"],
        model=build_model(model_code),
        task_type="image_to_video",
    )

    assert query_arguments == (42, [501], expected_provider_code)


def test_portrait_asset_rejects_asset_from_another_generation_provider(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        lambda user_id, record_ids, provider_code: [],
    )

    with pytest.raises(BusinessException, match="与当前模型平台不匹配"):
        GenerateService._validate_input_files(
            user_id=42,
            input_files=[build_task_input()],
            rule=GENERATION_TASK_RULES["image_to_video"],
            model=build_model("moma-seedance-2-0"),
            task_type="image_to_video",
        )


def test_provider_payload_forwards_persisted_asset_reference() -> None:
    task = SimpleNamespace(
        model=build_model(),
        task_type="image_to_video",
        params={},
        prompt="让人物挥手",
        negative_prompt=None,
        input_files=[
            {
                "ark_portrait_asset_id": 501,
                "role": "reference_image",
                "public_url": "asset://asset-20260821080000-abcde",
            }
        ],
    )

    payload = build_generation_provider_payload(task)

    assert payload["images"] == [
        {
            "url": "asset://asset-20260821080000-abcde",
            "role": "reference_image",
        }
    ]


@pytest.mark.parametrize(
    ("model_code", "handler", "provider_code", "model_id"),
    [
        (
            "doubao-seedance-2-0",
            HsfzSeedance20,
            "huoshanfangzhou",
            "doubao-seedance-2-0",
        ),
        (
            "doubao-seedance-2-5",
            HsfzSeedance25,
            "huoshanfangzhou",
            "doubao-seedance-2-5",
        ),
        ("oasis-seedance-2-0", OasSeedance20, "oasis", "doubao-seedance-2"),
        (
            "moma-seedance-2-0",
            MmSeedance20,
            "moma",
            "doubao-seedance-2-0-provider-id",
        ),
    ],
)
def test_backend_asset_snapshot_reaches_each_aiend_provider(
    model_code: str,
    handler: type,
    provider_code: str,
    model_id: str,
) -> None:
    task = SimpleNamespace(
        model=build_model(model_code),
        task_type="image_to_video",
        params={"resolution": "720p", "duration": 5},
        prompt="让人物挥手",
        negative_prompt=None,
        input_files=[
            {
                "ark_portrait_asset_id": 501,
                "role": "reference_image",
                "public_url": "asset://asset-20260821080000-abcde",
            }
        ],
    )

    backend_payload = build_generation_provider_payload(task)
    aiend_request = VideoGenerateRequest.model_validate(backend_payload)
    provider_payload = (handler.build_native_params if handler is OasSeedance20 else handler.build_params)(
        aiend_request,
        ProviderContext(
            provider_code=provider_code,
            model_code=model_code,
            model_id=model_id,
        ),
    )

    assert provider_payload["content"][1] == {
        "type": "image_url",
        "image_url": {"url": "asset://asset-20260821080000-abcde"},
        "role": "reference_image",
    }


def test_client_cannot_inject_trusted_asset_references() -> None:
    with pytest.raises(BusinessException, match="params不能包含系统字段"):
        GenerateService._validate_params(
            {
                "trusted_asset_references": [
                    {
                        "url": "asset://asset-not-owned",
                        "role": "reference_image",
                    }
                ]
            }
        )


def build_enabled_video_model(code: str):
    return SimpleNamespace(
        code=code,
        name="Seedance 2.0",
        provider=SimpleNamespace(code="test-provider"),
        model_type="video",
        input_types=["text", "image", "video"],
        output_types=["video"],
        default_params={"ratio": "16:9"},
        pricing_config={},
    )


def test_seedance_25_capabilities_expose_larger_reference_budget() -> None:
    capabilities = get_model_capabilities("doubao-seedance-2-5")

    assert capabilities["durations"][0] == 4
    assert capabilities["durations"][-1] == 30
    assert capabilities["max_reference_images"] == 30
    assert capabilities["max_reference_videos"] == 10
    assert capabilities["max_reference_audios"] == 10
    assert capabilities["max_reference_materials"] == 50
    assert capabilities["max_input_video_duration_seconds"] == 30


def test_prepare_seedance_25_allows_more_than_legacy_sixteen_files(
    monkeypatch,
) -> None:
    model = build_enabled_video_model("doubao-seedance-2-5")
    record_ids = list(range(501, 519))
    assets = [
        SimpleNamespace(
            id=record_id,
            source_file_id=10000 + index,
            source_file=SimpleNamespace(
                mime_type="image/jpeg",
                file_ext=".jpg",
                file_size=1024,
            ),
            asset_id=f"asset-20260901090000-{record_id}",
        )
        for index, record_id in enumerate(record_ids)
    ]

    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda _code: model)
    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        lambda user_id, record_ids, provider_code: assets,
    )
    monkeypatch.setattr(
        PricingService,
        "calculate_quote",
        lambda pricing_config, params, input_files, prompt, **identity: SimpleNamespace(
            point=11,
            pricing_snapshot={"mock": True},
        ),
    )

    request = GenerateTaskCreateSchema(
        model_code="doubao-seedance-2-5",
        task_type="image_to_video",
        prompt="Use many authorized portrait references for Seedance 2.5.",
        params={"resolution": "720p", "duration": 30},
        input_files=[
            GenerateTaskInputFileSchema(
                ark_portrait_asset_id=record_id,
                role="reference_image",
            )
            for record_id in record_ids
        ],
    )

    _prepared_model, _effective_params, input_snapshots, quote = (
        GenerateService._prepare_generation_request(
            user_id=42,
            request=request,
        )
    )

    assert len(input_snapshots) == 18
    assert quote.point == 11
    assert input_snapshots[0]["public_url"] == "asset://asset-20260901090000-501"


@pytest.mark.parametrize(
    (
        "model_code",
        "provider_code",
        "expected_portrait_provider",
        "handler",
        "aiend_provider_code",
        "model_id",
        "params",
        "expected_provider_values",
        "unexpected_provider_keys",
    ),
    [
        (
            "doubao-seedance-2-0",
            "volcengine",
            "volcengine",
            HsfzSeedance20,
            "huoshanfangzhou",
            "doubao-seedance-2-0",
            {
                "resolution": "720p",
                "duration": 5,
                "provider_options": {
                    "web_search": True,
                    "camera_fixed": True,
                    "safety_identifier": "stage3-volcengine",
                },
            },
            {"safety_identifier": "stage3-volcengine"},
            {"camera_fixed", "tools"},
        ),
        (
            "doubao-seedance-2-5",
            "volcengine",
            "volcengine",
            HsfzSeedance25,
            "huoshanfangzhou",
            "doubao-seedance-2-5",
            {
                "resolution": "720p",
                "duration": 5,
                "provider_options": {
                    "web_search": True,
                    "camera_fixed": True,
                    "safety_identifier": "stage3-volcengine-25",
                },
            },
            {"safety_identifier": "stage3-volcengine-25"},
            {"camera_fixed", "tools"},
        ),
        (
            "oasis-seedance-2-0",
            "oasis",
            "oasis",
            OasSeedance20,
            "oasis",
            "doubao-seedance-2",
            {
                "resolution": "1080p",
                "duration": 6,
                "provider_options": {
                    "camera_fixed": True,
                    "execution_expires_after": 3600,
                    "tools": [{"type": "watermark"}],
                },
            },
            {
                "execution_expires_after": 3600,
                "tools": [{"type": "watermark"}],
            },
            {"camera_fixed"},
        ),
        (
            "moma-seedance-2-0",
            "ecloud",
            "ecloud",
            MmSeedance20,
            "moma",
            "doubao-seedance-2-0-provider-id",
            {
                "resolution": "480p",
                "duration": 4,
                "provider_options": {
                    "web_search": True,
                    "callback_url": "https://example.com/moma/video-callback",
                },
            },
            {"callback_url": "https://example.com/moma/video-callback"},
            {"tools"},
        ),
    ],
)
def test_prepare_request_reaches_each_provider_with_own_asset_and_options(
    monkeypatch,
    model_code: str,
    provider_code: str,
    expected_portrait_provider: str,
    handler: type,
    aiend_provider_code: str,
    model_id: str,
    params: dict[str, object],
    expected_provider_values: dict[str, object],
    unexpected_provider_keys: set[str],
) -> None:
    model = build_enabled_video_model(model_code)
    asset = build_portrait_asset(
        record_id=501,
        asset_id=f"asset-20260831090000-{provider_code}",
    )
    requested_portrait_provider = None
    pricing_inputs = None

    def get_user_active_assets(user_id, record_ids, provider_code):
        nonlocal requested_portrait_provider
        requested_portrait_provider = provider_code
        assert user_id == 42
        assert record_ids == [501]
        return [asset]

    def calculate_quote(pricing_config, params, input_files, prompt, **identity):
        nonlocal pricing_inputs
        pricing_inputs = {
            "pricing_config": pricing_config,
            "params": params,
            "input_files": input_files,
            "prompt": prompt,
        }
        return SimpleNamespace(point=7, pricing_snapshot={"mock": True})

    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda _code: model)
    monkeypatch.setattr(
        ArkPortraitAssetMapper,
        "get_user_active_assets",
        get_user_active_assets,
    )
    monkeypatch.setattr(PricingService, "calculate_quote", calculate_quote)

    request = GenerateTaskCreateSchema(
        model_code=model_code,
        task_type="image_to_video",
        prompt=f"Make the authorized {provider_code} portrait wave to camera.",
        params=params,
        input_files=[build_task_input(501)],
    )

    prepared_model, effective_params, input_snapshots, quote = (
        GenerateService._prepare_generation_request(
            user_id=42,
            request=request,
        )
    )
    backend_payload = build_generation_provider_payload(
        SimpleNamespace(
            model=prepared_model,
            task_type=request.task_type,
            params=effective_params,
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            input_files=input_snapshots,
        )
    )
    aiend_request = VideoGenerateRequest.model_validate(backend_payload)
    provider_payload = (handler.build_native_params if handler is OasSeedance20 else handler.build_params)(
        aiend_request,
        ProviderContext(
            provider_code=aiend_provider_code,
            model_code=model_code,
            model_id=model_id,
        ),
    )

    assert requested_portrait_provider == expected_portrait_provider
    assert input_snapshots[0]["public_url"] == f"asset://{asset.asset_id}"
    assert pricing_inputs["input_files"] == input_snapshots
    assert quote.point == 7
    assert provider_payload["content"][1] == {
        "type": "image_url",
        "image_url": {"url": f"asset://{asset.asset_id}"},
        "role": "reference_image",
    }
    for key, value in expected_provider_values.items():
        assert provider_payload[key] == value
    for key in unexpected_provider_keys:
        assert key not in provider_payload


def test_prepare_request_keeps_regular_reference_image_flow_unchanged(
    monkeypatch,
) -> None:
    model = build_enabled_video_model("doubao-seedance-2-0")
    file_record = SimpleNamespace(
        id=101,
        file_type="image",
        mime_type="image/png",
        file_ext=".png",
        file_size=2048,
        metadata={},
        public_url="https://example.com/regular-reference.png",
    )

    monkeypatch.setattr(
        AiMapper,
        "get_enabled_model_by_code",
        lambda _code: model,
    )
    monkeypatch.setattr(
        "applications.hidata_backend.hidata_common_backend.src.service.generation_service.FileService.validate_input_files",
        lambda user_id, file_ids, allowed_file_types: [file_record],
    )
    monkeypatch.setattr(
        PricingService,
        "calculate_quote",
        lambda pricing_config, params, input_files, prompt, **identity: SimpleNamespace(
            point=3,
            pricing_snapshot={"mock": True},
        ),
    )

    request = GenerateTaskCreateSchema(
        model_code="doubao-seedance-2-0",
        task_type="image_to_video",
        prompt="Keep normal image references working.",
        params={"resolution": "720p", "duration": 5},
        input_files=[
            GenerateTaskInputFileSchema(
                file_id=101,
                role="reference_image",
            )
        ],
    )

    prepared_model, effective_params, input_snapshots, _quote = (
        GenerateService._prepare_generation_request(
            user_id=42,
            request=request,
        )
    )
    backend_payload = build_generation_provider_payload(
        SimpleNamespace(
            model=prepared_model,
            task_type=request.task_type,
            params=effective_params,
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            input_files=input_snapshots,
        )
    )

    assert input_snapshots[0]["public_url"] == file_record.public_url
    assert "ark_portrait_asset_id" not in input_snapshots[0]
    assert backend_payload["images"] == [
        {
            "url": file_record.public_url,
            "role": "reference_image",
        }
    ]
