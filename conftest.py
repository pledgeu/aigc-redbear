"""Repository regressions are offline; live checks belong in explicit tools."""
import socket
from pathlib import Path
from unittest.mock import patch

import pytest
from django.db.backends.base.base import BaseDatabaseWrapper


@pytest.fixture(autouse=True)
def offline_services(monkeypatch):
    def deny_network(*args, **kwargs):
        raise AssertionError('Mock external network calls in repository regression tests')

    def deny_database(*args, **kwargs):
        raise AssertionError('Mock database access in repository regression tests')

    monkeypatch.setattr(socket.socket, 'connect', deny_network)
    monkeypatch.setattr(socket.socket, 'connect_ex', deny_network)
    monkeypatch.setattr(BaseDatabaseWrapper, 'ensure_connection', deny_database)


# The retired adapter tests exercise a frozen registry. It is never deployed.
from applications.hidata_aiend.src.config.yaml_loader import yaml_loader
from applications.hidata_backend.shared.providers import hispeed

_load_yaml = yaml_loader.load


def _offline_yaml(filename):
    if filename == "model.yaml":
        filename = Path(__file__).parent / "applications/hidata_aiend/tests/fixtures/legacy-model.yaml"
    return _load_yaml(filename)


# Only pre-existing adapter tests need the old factory singleton. New registry
# instances and all application entrypoints use the production YAML.
with patch.object(yaml_loader, "load", _offline_yaml):
    from applications.hidata_aiend.src.factory.model_registry import model_registry as _legacy_registry

# Run the upstream compatibility suites with their original routing graph.
# Explicit opt-in keeps new tests on the same gateway policy as production.
_LEGACY_SUITES = {
    "test_alibailian_happywan", "test_apiyi_failure_routing", "test_ark_portrait_asset_service",
    "test_model_registry", "test_canvas_generation_binding", "test_canvas_portrait_generation",
    "test_canvas_quote_preview", "test_canvas_subtitle_generation", "test_source_model_additions",
    "test_dreamkey_audio", "test_generation_ark_portrait_asset", "test_generation_completed_recovery",
    "test_generation_provider_failover", "test_generation_queue_resilience", "test_hispeed_billing_core",
    "test_hispeed_billing_surface", "test_hispeed_bug_regressions", "test_hispeed_dashboard",
    "test_hispeed_media_scope", "test_hispeed_operations", "test_hispeed_seedance25",
    "test_hispeed_submission_prepare", "test_hispeed_supplier_billing", "test_hispeed_supplier_runtime",
    "test_hispeed_token6688", "test_hispeed_v2_regressions", "test_hispeed_video",
    "test_jinchuan_capability_preflight", "test_jinchuan_preflight", "test_jinchuan_routes_pricing",
    "test_model_access", "test_model_route_runtime", "test_model_routing_admin",
    "test_open_chat", "test_open_compat", "test_open_image_connection_execution",
    "test_open_media_connections", "test_open_platform_api", "test_open_platform_limits",
    "test_open_platform_timing", "test_open_publication_contract", "test_open_publication_versions",
    "test_open_webhooks", "test_openai_image_edits", "test_poll_identity",
    "test_preferred_provider_chain", "test_provider_balances", "test_provider_failover_lease",
    "test_register_hispeed_seedance25", "test_sd25_model_alias", "test_seedance25_catalog_identity",
    "test_source_feature_contract", "test_suno_audio", "test_tencent_image_history",
    "test_video_mode_selection", "test_video_prompt_preflight", "test_wavespeed_grok_rollout",
    "test_xiaojuzi_a1", "test_xiaojuzi_pricing",
}


@pytest.fixture(autouse=True)
def provider_contract(request, monkeypatch):
    if request.path.stem in _LEGACY_SUITES:
        monkeypatch.setattr(hispeed, "uses_hispeed_catalog", lambda: False)
        monkeypatch.setattr(yaml_loader, "load", _offline_yaml)


@pytest.fixture
def app_mode():
    assert hispeed.uses_hispeed_catalog()
