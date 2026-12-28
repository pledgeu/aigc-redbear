# ruff: noqa: E402
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from django.db.backends.base.base import BaseDatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import (
    AiMapper,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    model_access_service as policies,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import model_route_runtime
    monkeypatch.setattr(model_route_runtime.redis_util, "ttl", lambda key: 0)
    def blocked(*args, **kwargs):
        raise AssertionError("No database access is permitted")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", blocked)
    monkeypatch.setattr(policies, "read_access", lambda code: policies.ModelAccess())
    monkeypatch.setattr(
        policies, "read_provider_policy", lambda family="seedance2.0": None
    )


def model(code, provider):
    return SimpleNamespace(code=code, provider=SimpleNamespace(code=provider, status=1))


def test_access_validation_and_selected_hidden_modes():
    assert policies.is_allowed(policies.ModelAccess(), 8)
    assert policies.is_allowed(policies.ModelAccess(allowed_user_ids=[8]), 8)
    assert not policies.is_allowed(policies.ModelAccess(allowed_user_ids=[8]), 9)
    assert not policies.is_allowed(policies.ModelAccess(hidden_user_ids=[8]), 8)
    assert not policies.is_allowed(policies.ModelAccess(is_hidden=True), 8)
    with pytest.raises(ValidationError):
        policies.ModelAccess(allowed_user_ids=[0])
    with pytest.raises(ValidationError):
        policies.ModelAccess(allowed_user_ids=[8], hidden_user_ids=[9])


def test_policy_rejects_unallowed_primary_and_duplicate():
    with pytest.raises(ValidationError):
        policies.ProviderPolicy(
            enabled_provider_codes=["rayix"], primary_provider_code="huoshanfangzhou"
        )
    with pytest.raises(ValidationError):
        policies.ProviderPolicy(
            enabled_provider_codes=["rayix", "rayix"], primary_provider_code="rayix"
        )


def test_unconfigured_policy_preserves_current_provider(monkeypatch):
    original = model("doubao-seedance-2-0", "huoshanfangzhou")
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: original)
    assert policies.select_generation_model(8, original.code) is original


def test_explicit_preference_selects_once_and_skips_unavailable(monkeypatch):
    first = model("doubao-seedance-2-0", "huoshanfangzhou")
    other = model("rayix-seedance-2-0", "rayix")
    catalog = {first.code: first, other.code: other}
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", catalog.get)
    monkeypatch.setattr(
        policies,
        "read_provider_policy",
        lambda family="seedance2.0": (
            policies.ProviderPolicy(
                enabled_provider_codes=["huoshanfangzhou", "rayix"],
                primary_provider_code="rayix",
            )
            if family == "seedance2.0"
            else None
        ),
    )
    assert policies.select_generation_model(8, first.code) is other
    catalog.pop(other.code)
    assert policies.select_generation_model(8, first.code) is first


def test_requested_restriction_cannot_be_bypassed_by_other_provider(monkeypatch):
    first = model("doubao-seedance-2-0", "huoshanfangzhou")
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: first)
    monkeypatch.setattr(
        policies, "read_access", lambda code: policies.ModelAccess(is_hidden=True)
    )
    with pytest.raises(BusinessException):
        policies.select_generation_model(8, first.code)


def test_catalog_collapses_only_explicit_policy_and_respects_access(monkeypatch):
    monkeypatch.setattr(
        policies.SystemConfig, "objects", SimpleNamespace(filter=lambda **kwargs: [])
    )
    first = model("doubao-seedance-2-0", "huoshanfangzhou")
    other = model("rayix-seedance-2-0", "rayix")
    monkeypatch.setattr(
        AiMapper,
        "get_enabled_model_by_code",
        {first.code: first, other.code: other}.get,
    )
    assert policies.catalog_excluded_codes(8) == []
    monkeypatch.setattr(
        policies,
        "read_provider_policy",
        lambda family="seedance2.0": (
            policies.ProviderPolicy(
                enabled_provider_codes=["huoshanfangzhou", "rayix"],
                primary_provider_code="rayix",
            )
            if family == "seedance2.0"
            else None
        ),
    )
    assert set(policies.catalog_excluded_codes(8)) == {first.code, "jinchuan-seedance-2-0", "token6688-stable-seedance-2-0"}


@pytest.mark.parametrize(
    "family,requested,expected",
    [
        ("image2", "gpt-image-2-image-edit", "azure-gpt-image-2-image-edit"),
        (
            "image2.5",
            "gpt-image-2-5-text-to-image",
            "azure-gpt-image-2-5-text-to-image",
        ),
        ("minimax-h3", "minimax-h3", "rayix-minimax-h3"),
    ],
)
def test_family_mode_preserved_and_no_acl_bypass(
    monkeypatch, family, requested, expected
):
    provider = "rayix" if family == "minimax-h3" else "azure_openai"
    original = model(requested, "minimax" if family == "minimax-h3" else "wavespeed")
    alternate = model(expected, provider)
    monkeypatch.setattr(
        AiMapper,
        "get_enabled_model_by_code",
        {requested: original, expected: alternate}.get,
    )
    monkeypatch.setattr(
        policies,
        "read_provider_policy",
        lambda family="seedance2.0": policies.ProviderPolicy(
            enabled_provider_codes=[provider], primary_provider_code=provider
        ),
    )
    assert policies.select_generation_model(8, requested) is alternate
    monkeypatch.setattr(
        policies,
        "read_access",
        lambda code: (
            policies.ModelAccess(hidden_user_ids=[8])
            if code == expected
            else policies.ModelAccess()
        ),
    )
    with pytest.raises(BusinessException) as error:
        policies.select_generation_model(8, requested)
    assert error.value.status_code == 503


def test_unconfigured_family_preserves_original(monkeypatch):
    original = model("gpt-image-2-image-edit", "wavespeed")
    monkeypatch.setattr(
        AiMapper, "get_enabled_model_by_code", {original.code: original}.get
    )
    assert policies.select_generation_model(8, original.code) is original


def test_failover_respects_policy_mode_and_acl(monkeypatch):
    code = "gpt-image-2-image-edit"
    alternate = model("azure-gpt-image-2-image-edit", "azure_openai")
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", {alternate.code: alternate}.get)
    monkeypatch.setattr(policies, "read_provider_policy", lambda family:
                        policies.ProviderPolicy(enabled_provider_codes=["wavespeed", "azure_openai"],
                                                primary_provider_code="wavespeed"))
    assert policies.select_fallback_model(8, code, ["wavespeed"]) is alternate
    assert policies.select_fallback_model(8, code, ["wavespeed", "azure_openai"]) is None
    monkeypatch.setattr(policies, "read_access", lambda name:
                        policies.ModelAccess(is_hidden=name == alternate.code))
    assert policies.select_fallback_model(8, code, ["wavespeed"]) is None


def test_failover_can_resolve_apiyi_despite_shared_wavespeed_model_code(monkeypatch):
    code = "gpt-image-2-image-edit"
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: model(code, "wavespeed"))
    monkeypatch.setattr(policies.AiModel, "objects", SimpleNamespace(
        filter=lambda **kw: SimpleNamespace(exists=lambda: kw == {"code": code, "status": 1})))
    apiyi = SimpleNamespace(code="apiyi", status=1)
    monkeypatch.setattr(policies.AiProvider, "objects", SimpleNamespace(
        filter=lambda **kw: SimpleNamespace(first=lambda: apiyi if kw == {"code": "apiyi", "status": 1} else None)))
    selected = policies.select_fallback_model(8, code, ["wavespeed", "azure_openai"])
    assert selected.code == code
    assert selected.provider is apiyi


@pytest.mark.parametrize("requested_code", [
    "seedance2.5", "jinchuan-seedance-2-5", "xiaojuzi-seedance-2-5-full",
])
def test_seedance25_switches_provider_without_changing_public_pricing(monkeypatch, requested_code):
    fullcup = model("jinchuan-seedance-2-5", "jinchuan")
    xiaojuzi = model("xiaojuzi-seedance-2-5-full", "xiaojuzi")
    catalog = {fullcup.code: fullcup, xiaojuzi.code: xiaojuzi}
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", catalog.get)
    policy = policies.ProviderPolicy(
        enabled_provider_codes=["jinchuan", "xiaojuzi"],
        primary_provider_code="jinchuan",
    )
    monkeypatch.setattr(policies, "read_provider_policy", lambda family="seedance2.0": policy)

    selected = policies.select_generation_model(8, requested_code)
    assert selected.code == fullcup.code
    assert selected.provider.code == "jinchuan"
    assert selected.name == "seedance2.5"
    assert selected.pricing_model_code == "jinchuan-seedance-2-5"
    assert selected.pricing_config["quote_rule"]["price_per_second"] == {"480p": "0.80", "720p": "1.20", "1080p": "1.90"}

    policy = policies.ProviderPolicy(
        enabled_provider_codes=["jinchuan", "xiaojuzi"],
        primary_provider_code="xiaojuzi",
    )
    switched = policies.select_generation_model(8, requested_code)
    fallback = policies.select_fallback_model(8, requested_code, ["jinchuan"])
    assert switched.code == xiaojuzi.code
    assert fallback.code == xiaojuzi.code
    assert switched.pricing_config == fallback.pricing_config == selected.pricing_config


def test_c3_is_not_a_seedance25_policy_route_or_fallback(monkeypatch):
    c3 = model("xiaojuzi-seedance-2-5-c3", "xiaojuzi")
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", {c3.code: c3}.get)
    monkeypatch.setattr(policies, "read_provider_policy", lambda family:
                        policies.ProviderPolicy(enabled_provider_codes=["jinchuan"], primary_provider_code="jinchuan"))
    assert policies.select_generation_model(8, c3.code) is c3
    assert policies.select_fallback_model(8, "seedance2.5", ["jinchuan"]) is None


@pytest.mark.parametrize('family', ['image2', 'image2.5', 'nano-banana-2', 'nano-banana-pro', 'nano-banana-2-1'])
@pytest.mark.parametrize('mode', [0, 1])
def test_primary_apiyi_preserves_mode_and_catalog_owner(monkeypatch, family, mode):
    code = policies.FAMILY_ROUTES[family]['apiyi'][mode]
    original = policies.AiModel(id=123, code=code, status=1,
                               provider=policies.AiProvider(id=1, code='wavespeed', status=1))
    monkeypatch.setattr(AiMapper, 'get_enabled_model_by_code', lambda name: original if name == code else None)
    apiyi = policies.AiProvider(id=2, code='apiyi', status=1)
    monkeypatch.setattr(policies.AiProvider, 'objects', SimpleNamespace(
        filter=lambda **kw: SimpleNamespace(first=lambda: apiyi)))
    monkeypatch.setattr(policies, 'read_provider_policy', lambda family:
        policies.ProviderPolicy(enabled_provider_codes=['apiyi'], primary_provider_code='apiyi'))
    selected = policies.select_generation_model(8, code)
    assert selected.code == code
    assert selected.provider is apiyi
    assert original.provider.code == 'wavespeed'
    monkeypatch.setattr(policies, 'read_access', lambda code: policies.ModelAccess(is_hidden=True))
    with pytest.raises(BusinessException):
        policies.select_generation_model(8, code)
