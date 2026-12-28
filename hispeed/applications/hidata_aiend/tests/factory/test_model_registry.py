from typing import Any

import pytest

from applications.hidata_aiend.src.factory.model_registry import ModelRegistry
from applications.hidata_aiend.src.factory.provider_factory import (
    ProviderFactory,
    lazy_provider,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


def make_config(image_models: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "models": {
            "text": {},
            "image": image_models,
            "video": {},
            "audio": {},
        },
    }


def test_qualified_reference_resolves_same_model_for_different_providers() -> None:
    registry = ModelRegistry(
        make_config(
            {
                "provider_a": {"shared-model": {"model_env": "MODEL_A"}},
                "provider_b": {"shared-model": {"model_env": "MODEL_B"}},
            }
        )
    )

    first = registry.resolve("image", "provider_a/shared-model")
    second = registry.resolve("image", "provider_b/shared-model")

    assert first.model_ref == "provider_a/shared-model"
    assert first.model_env == "MODEL_A"
    assert second.model_ref == "provider_b/shared-model"
    assert second.model_env == "MODEL_B"


def test_unqualified_duplicate_model_is_rejected_as_ambiguous() -> None:
    registry = ModelRegistry(
        make_config(
            {
                "provider_a": {"shared-model": {"model_env": "MODEL_A"}},
                "provider_b": {"shared-model": {"model_env": "MODEL_B"}},
            }
        )
    )

    with pytest.raises(BusinessException, match="provider/model") as exc_info:
        registry.resolve("image", "shared-model", model_label="图片")

    assert "provider_a/shared-model" in str(exc_info.value)
    assert "provider_b/shared-model" in str(exc_info.value)


def test_unique_legacy_model_name_remains_supported() -> None:
    registry = ModelRegistry(
        make_config({"provider_a": {"unique-model": {"model_env": "UNIQUE_MODEL"}}})
    )

    resolved = registry.resolve("image", "unique-model")

    assert resolved.model_ref == "provider_a/unique-model"


def test_provider_factory_uses_handler_model_code_and_canonical_ref(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Handler:
        @staticmethod
        def generate() -> None:
            return None

    handler = Handler()
    registry = ModelRegistry(
        make_config(
            {
                "provider_a": {
                    "public-model": {
                        "model_env": "PROVIDER_MODEL_ID",
                        "handler_model_code": "internal-builder-code",
                    }
                }
            }
        )
    )
    monkeypatch.setenv("PROVIDER_MODEL_ID", "provider-real-model-id")
    factory = ProviderFactory(
        modality="image",
        model_label="图片",
        handlers={"provider_a": handler},
        registry=registry,
    )

    resolved_handler, context = factory.get_model("provider_a/public-model")

    assert resolved_handler is handler
    assert context.provider_code == "provider_a"
    assert context.model_code == "internal-builder-code"
    assert context.model_id == "provider-real-model-id"
    assert context.model_ref == "provider_a/public-model"


def test_provider_factory_loads_provider_lazily(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = ModelRegistry(
        make_config({"provider_a": {"public-model": {"model_env": "MODEL_ID"}}})
    )
    monkeypatch.setenv("MODEL_ID", "provider-real-model-id")
    factory = ProviderFactory(
        modality="image",
        model_label="图片",
        handlers={
            "provider_a": lazy_provider(
                "applications.hidata_aiend.tests.fixtures.missing_provider",
                "handler",
            )
        },
        registry=registry,
    )

    with pytest.raises(RuntimeError, match="Provider依赖未安装"):
        factory.get_model("provider_a/public-model")


def test_live_registry_supports_qualified_and_legacy_references() -> None:
    registry = ModelRegistry()

    qualified = registry.resolve("image", "wavespeed/gpt-image-2-text-to-image")
    legacy = registry.resolve("image", "gpt-image-2-text-to-image")

    assert qualified == legacy
    assert qualified.model_ref == "wavespeed/gpt-image-2-text-to-image"
