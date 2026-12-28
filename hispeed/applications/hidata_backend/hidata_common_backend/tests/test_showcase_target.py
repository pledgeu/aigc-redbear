# ruff: noqa: E402
from contextlib import nullcontext
from types import SimpleNamespace as Row
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.model import (  # noqa: F401
    files_model,
    users_model,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    showcase_domain_adapters as adapters,
    showcase_resource_service as resources,
    showcase_service as service,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_adapter import (
    snapshot_sha256,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_project_adapters import (
    detach_project_media,
    restore_snapshot_resources,
)
from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import (
    ShowcaseStorage,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def test_media_snapshot_detaches_owner_and_has_stable_digest():
    original = {"user_id": 7, "nodes": [{"image_url": "/api/upload/content/91"}]}
    payload, specs = detach_project_media(original)
    original["nodes"].clear()
    assert payload["user_id"] is None and len(payload["nodes"]) == 1
    assert specs[0].source_file_id == 91
    assert snapshot_sha256(payload) == snapshot_sha256(
        dict(reversed(list(payload.items())))
    )
    restored = restore_snapshot_resources(payload, {specs[0].logical_key: 102})
    assert restored["nodes"][0]["image_url"] == "/api/upload/content/102"
    assert "user_id" not in restored


def test_file_identity_is_remapped_to_numeric_target_id_and_secrets_are_removed():
    payload, specs = detach_project_media(
        {"file_id": 91, "api_key": "secret", "config": {"authorization": "secret"}}
    )
    assert "secret" not in str(payload)
    restored = restore_snapshot_resources(payload, {specs[0].logical_key: 102})
    assert restored["file_id"] == 102


@pytest.mark.parametrize("reverse", [False, True])
def test_url_and_numeric_file_alias_share_one_resource_in_both_orders(reverse):
    pairs = [("image_url", "/api/upload/content/91"), ("file_id", 91)]
    payload, specs = detach_project_media(dict(reversed(pairs) if reverse else pairs))
    assert len(specs) == 1
    restored = restore_snapshot_resources(payload, {specs[0].logical_key: 102})
    assert restored == {"image_url": "/api/upload/content/102", "file_id": 102}


def test_gallery_queries_only_load_supported_projects():
    supported = {"canvas"}
    assert set(adapters.default_showcase_adapters()) == supported
    assert set(service.SHOWCASE_PROJECT_TYPES) == supported
    for query in (service.ShowcaseMapper._public_query(), service.ShowcaseMapper._admin_query()):
        sql, args = query.query.sql_with_params()
        assert '"project_type" IN' in sql
        assert supported <= set(args)


def test_admin_preview_requires_role_before_reading_any_snapshot(monkeypatch):
    denied = Mock(side_effect=BusinessException("forbidden", 403))
    monkeypatch.setattr(service.ShowcaseService, "_require_admin", denied)
    query = Mock(side_effect=AssertionError("must not read before admin authorization"))
    monkeypatch.setattr(service.ShowcaseProject.objects, "select_related", query)
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.admin_replay(7, "private")
    assert error.value.status_code == 403
    query.assert_not_called()


def test_disabled_showcase_routes_fail_before_database_lookup(monkeypatch):
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    from applications.hidata_backend.hidata_common_backend.src.controller import (
        showcase_controller as controller,
    )

    monkeypatch.setattr(controller.settings, "SHOWCASE_ENABLED", False)
    query = Mock(
        side_effect=AssertionError("disabled route must not read gallery tables")
    )
    monkeypatch.setattr(service.ShowcaseMapper, "list_public_projects", query)
    app = FastAPI()
    app.include_router(controller.showcase_router)

    @app.exception_handler(BusinessException)
    def handle(request, error):
        return JSONResponse({"message": error.message}, status_code=error.status_code)

    response = TestClient(app).get("/api/showcase/projects")
    assert response.status_code == 503
    query.assert_not_called()


def test_publish_payload_cannot_supply_owner_or_raw_snapshot():
    from pydantic import ValidationError

    from applications.hidata_backend.hidata_common_backend.src.schema.showcase_schema import (
        ShowcasePublishRequest,
    )

    with pytest.raises(ValidationError):
        ShowcasePublishRequest(
            project_type="canvas",
            source_project_key="owned",
            idempotency_key="publish-key",
            owner_user_id=91,
            snapshot_payload={"private": "data"},
        )


def test_moderation_lock_targets_only_project_not_nullable_joins(monkeypatch):
    query = Mock()
    query.select_for_update.return_value.filter.return_value.first.return_value = None
    monkeypatch.setattr(service.ShowcaseProject, "objects", query)
    service.ShowcaseMapper.get_project_for_moderation("public")
    query.select_for_update.assert_called_once_with()
    query.select_for_update.return_value.select_related.assert_not_called()


def test_private_remix_browser_delivery_signs_only_after_existing_owner_gate(
    monkeypatch,
):
    from applications.hidata_backend.hidata_common_backend.src.controller import (
        upload_controller,
    )

    signed = Mock(return_value="https://owned.example.com/signed")
    monkeypatch.setattr(ShowcaseStorage, "build_access_url", signed)
    record = Row(metadata={"source": "showcase_remix"}, storage_path="owned-path")
    assert upload_controller._provider_url(record).endswith("/signed")
    signed.assert_called_once_with("owned-path")


def test_canvas_source_is_scoped_to_current_owner(monkeypatch):
    query = Mock()
    query.filter.return_value.exclude.return_value.first.return_value = None
    monkeypatch.setattr(adapters.Canvas, "objects", query)
    with pytest.raises(BusinessException) as error:
        adapters.CanvasAdapter().capture_owned_project(7, "other-canvas")
    assert error.value.status_code == 404
    query.filter.assert_called_once_with(user_id=7, canvas_no="other-canvas")


def test_materialization_rejects_unowned_file_before_storage_copy(monkeypatch):
    query = Mock()
    query.filter.return_value.filter.return_value.first.return_value = None
    monkeypatch.setattr(resources.File, "objects", query)
    with pytest.raises(BusinessException):
        resources.ShowcaseResourceService._resolve_owned_file(7, {"source_file_id": 91})
    query.filter.assert_called_once_with(user_id=7, status=1)


def test_external_resource_cannot_become_managed_object(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.utils.oss_util import OssUtil
    monkeypatch.setattr(
        OssUtil, "_get_domain", lambda: "https://owned.example.com"
    )
    assert (
        ShowcaseStorage.extract_managed_object_key("https://attacker.example/x") is None
    )
    assert ShowcaseStorage.extract_managed_object_key(
        "hidata_ai/users/7/images/" + "a" * 32 + ".png"
    )


def test_offline_project_is_not_replayable(monkeypatch):
    monkeypatch.setattr(
        service.ShowcaseMapper, "get_public_project", lambda public_id, viewer_id=None: None
    )
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.replay("offline")
    assert error.value.status_code == 404


def test_same_remix_key_for_another_project_is_rejected(monkeypatch):
    monkeypatch.setattr(service.transaction, "atomic", lambda **kwargs: nullcontext())
    monkeypatch.setattr(
        service.ShowcaseMapper, "get_public_project", lambda public_id, viewer_id=None: Row(id=2)
    )
    monkeypatch.setattr(
        service.ShowcaseMapper,
        "lock_or_create_remix",
        lambda **kwargs: (Row(showcase_project_id=3), False),
    )
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.remix(7, "public", Row(idempotency_key="one-key"))
    assert error.value.status_code == 409


def test_clone_uses_target_revision_schema_and_clears_execution_handles(monkeypatch):
    created = Mock(side_effect=lambda **values: Row(id=5, **values))
    revision = Mock()
    monkeypatch.setattr(adapters.Canvas.objects, "create", created)
    monkeypatch.setattr(adapters.CanvasRevision.objects, "create", revision)
    payload = {
        "title": "original",
        "nodes": [
            {
                "id": "node1",
                "type": "text",
                "data": {"task_id": "old-paid", "prompt": "safe"},
            }
        ],
        "edges": [],
        "viewport": {},
    }
    # Call undecorated implementation: no database transaction is executed.
    result = adapters.CanvasAdapter.clone_snapshot.__wrapped__(
        adapters.CanvasAdapter(), 7, payload, {}, "copy"
    )
    values = created.call_args.kwargs
    assert values["user_id"] == 7 and "old-paid" not in str(values)
    assert result.target_path.startswith("/canvas/canvas-")
    assert revision.call_args.kwargs["revision_no"] == 1
    assert "document" in revision.call_args.kwargs
