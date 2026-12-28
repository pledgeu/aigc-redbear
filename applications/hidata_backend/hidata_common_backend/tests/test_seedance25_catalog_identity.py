from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from django.db.backends.base.base import BaseDatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.service import model_access_service as routing
from applications.hidata_backend.hidata_common_backend.src.service.ai_service import AiService


@pytest.fixture(autouse=True)
def no_database(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Unexpected database access")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", blocked)
    monkeypatch.setattr(routing, "read_provider_policy", lambda family: None)


@pytest.mark.parametrize("name", ["Seedance2--5", "seedance2.5", "FullCup 视频"])
def test_seedance25_catalog_keeps_the_administrator_display_name(monkeypatch, name):
    model = SimpleNamespace(
        id=25, code="jinchuan-seedance-2-5", name=name, model_type="video",
        input_types=["text", "image"], output_types=["video"], default_params={},
        provider=SimpleNamespace(id=3, code="jinchuan", name="FullCup AI", provider_type="api"),
    )

    response = AiService._build_model_response(model)

    assert response.name == model.name
    assert response.code == "jinchuan-seedance-2-5"
    assert response.provider.code == "jinchuan"

    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    monkeypatch.setattr(AiMapper, "get_enabled_model_by_code", lambda code: model if code == model.code else None)
    monkeypatch.setattr(routing, "read_access", lambda code: routing.ModelAccess())
    monkeypatch.setattr(routing, "read_provider_policy", lambda family: routing.ProviderPolicy(
        enabled_provider_codes=["jinchuan"], primary_provider_code="jinchuan",
    ))
    selected = routing.select_generation_model(4, "seedance2.5")
    assert selected.name == name
    assert selected.code == model.code
    assert model.name == name
