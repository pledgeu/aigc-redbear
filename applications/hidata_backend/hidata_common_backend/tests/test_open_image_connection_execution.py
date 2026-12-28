"""Verify fixed routing from the worker entry and recovery after an ambiguous paid POST."""
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.service import open_image_connection_service as store


@pytest.fixture
def connection(monkeypatch):
    key = Fernet.generate_key()
    monkeypatch.setenv("HIDATA_OPEN_IMAGE_MASTER_KEY",key.decode())
    monkeypatch.setattr(store.OpenImageConnection.objects,"create", lambda **vals: SimpleNamespace(**vals,id=uuid4(),enabled=True,created_at="now"))
    row=store.create_connection(label="Studio A",base_url="https://studio.example.com/v1/",
                                upstream_model="image-a",api_key="test-credential")
    assert Fernet(key).decrypt(row.encrypted_key.encode()) == b"test-credential"
    assert "credential" not in store.connection_view(row).values()
    assert not {"encrypted_key","secret_ref","api_key"}.intersection(store.connection_view(row))
    return row


def test_worker_recovers_same_paid_result_with_disabled_connection(connection,monkeypatch):
    row=connection
    row.enabled=False
    lookup=Mock(return_value=row)
    monkeypatch.setattr(store,"get_connection",lookup)
    invoke=Mock(return_value={"images":[{"url":"https://media.example.com/picture.png"}]})
    monkeypatch.setattr(store.aiend_client,"open_image",invoke)
    task=worker_task(row)
    def save(_,job,**options):
        task.result_summary["_provider_job"]=job
        return 1
    monkeypatch.setattr(generation.GenerationMapper,"save_provider_job",save)
    first=generation.GenerateService._advance_routed_generation(task)
    assert generation.GenerateService._advance_routed_generation(task)==first
    lookup.assert_called_once_with(str(row.id))
    invoke.assert_called_once_with("generate",{"connection":store.connection_snapshot(row),
                                               "prompt":"picture","size":"1024x1024","quality":"high"})
    assert row.encrypted_key not in str(task.result_summary)
    assert task.result_summary["_provider_job"]["route"]["open_image_connection_id"]==str(row.id)


def worker_task(row):
    route={"model_code":"openimg-model","provider_code":"openai_images_v1",
           "attempted_providers":["openai_images_v1"],"open_image_connection_id":str(row.id)}
    return SimpleNamespace(id=19,task_id="test-19",user_id=3,prompt="picture",task_type="text_to_image",
        input_files=[],params={"quality":"high","base_url":"https://user-supplied.example.com"},
        result_summary={"_provider_job":{"route":route}},provider_task_id=None,started_at=None)


def test_worker_never_repeats_ambiguous_submission(connection,monkeypatch):
    task=worker_task(connection)
    monkeypatch.setattr(store,"get_connection",lambda _:connection)
    invoke=Mock(side_effect=generation.AiendClientError("unknown","OPEN_IMAGE_TRANSPORT",502))
    monkeypatch.setattr(store.aiend_client,"open_image",invoke)
    def save(_,job,**options):
        task.result_summary["_provider_job"]=job
        return 1
    monkeypatch.setattr(generation.GenerationMapper,"save_provider_job",save)
    for _ in range(2):
        with pytest.raises(generation.ProviderSubmissionUnknown):
            generation.GenerateService._advance_routed_generation(task)
    invoke.assert_called_once()


def test_legacy_catalog_excludes_open_image_provider_even_in_published_scope(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.mapper.ai_mapper import AiMapper
    from applications.hidata_backend.hidata_common_backend.src.utils.open_image_context import published_image_allowed

    model_code = "openimg-first"
    legacy_sql, legacy_args = AiMapper._build_enabled_models_queryset().query.sql_with_params()
    assert "NOT" in legacy_sql and "openai_images_v1" in legacy_args
    # The model-by-code resolver shares the filtered query for callers without the trusted scope.
    from django.db.models.query import QuerySet
    monkeypatch.setattr(QuerySet, "first", lambda qs: qs.query.sql_with_params()[1])
    assert "openai_images_v1" in AiMapper.get_enabled_model_by_code(model_code)
    with store.published_image_request(model_code):
        assert published_image_allowed(model_code)
        assert "openai_images_v1" not in AiMapper.get_enabled_model_by_code(model_code)
        assert "openai_images_v1" in AiMapper.get_enabled_model_by_code("openimg-second")
        assert "openai_images_v1" in AiMapper._build_enabled_models_queryset().query.sql_with_params()[1]
    assert not published_image_allowed(model_code)


def test_legacy_quote_cannot_freeze_or_send_dynamic_model_from_customer_params(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import model_access_service
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

    model = SimpleNamespace(code="openimg-first", provider=SimpleNamespace(code="openai_images_v1"))
    monkeypatch.setattr(model_access_service, "select_generation_model", lambda *_: model)
    request = SimpleNamespace(model_code=model.code, task_type="text_to_image",
                              params={"open_image_connection_id":str(uuid4()), "published_image_request":model.code})
    next_step = Mock(side_effect=StopIteration)
    monkeypatch.setattr(generation.GenerateService, "_validate_model_and_task", next_step)
    with pytest.raises(BusinessException) as exc:
        generation.GenerateService._prepare_generation_request(7, request)
    assert exc.value.status_code == 404
    next_step.assert_not_called()
    with store.published_image_request(model.code), pytest.raises(StopIteration):
        generation.GenerateService._prepare_generation_request(7, request)
