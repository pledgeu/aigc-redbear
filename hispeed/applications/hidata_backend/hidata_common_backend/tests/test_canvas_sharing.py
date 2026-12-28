from contextlib import nullcontext
from types import SimpleNamespace as Row
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()
from applications.hidata_backend.hidata_common_backend.src.schema.showcase_schema import CanvasShareRequest, ShowcaseModerationRequest
from applications.hidata_backend.hidata_common_backend.src.service.canvas_share_snapshot import select_share_graph, share_source_key
from applications.hidata_backend.hidata_common_backend.src.service import showcase_service as service, showcase_domain_adapters as adapters
from applications.hidata_backend.hidata_common_backend.src.service.showcase_adapter import ShowcaseCapturedSnapshot, snapshot_sha256
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


def test_node_share_keeps_upstream_cycle_and_excludes_unrelated_and_downstream():
    nodes = [{"id": key, "inputs": {"prompt": key}} for key in "abcde"]
    edges = [{"id": str(i), "source": a, "target": b} for i, (a, b) in enumerate([("a", "b"), ("b", "c"), ("c", "a"), ("c", "d")])]
    selected, links = select_share_graph(nodes, edges, "c")
    assert {node["id"] for node in selected} == set("abc")
    assert len(links) == 3
    selected[0]["inputs"]["prompt"] = "changed"
    assert nodes[0]["inputs"]["prompt"] == "a"
    with pytest.raises(BusinessException):
        select_share_graph(nodes, edges, "unknown")
    with pytest.raises(BusinessException):
        select_share_graph([], [], None)
    assert len(select_share_graph(nodes, edges, None)[0]) == 5


def test_share_identity_separates_project_and_each_node():
    keys = {share_source_key("project", node) for node in [None, "a", "b"]}
    assert len(keys) == 3
    assert all(len(key) <= 128 for key in keys)
    assert share_source_key("project", "a") == share_source_key("project", "a")


def test_uploaded_audio_aliases_are_detached_and_keep_audio_type():
    from applications.hidata_backend.hidata_common_backend.src.service.showcase_project_adapters import detach_project_media, restore_snapshot_resources
    nodes, edges = select_share_graph([{"id": "audio", "type": "music", "data": {"src": "/api/upload/content/91"}, "outputs": {"cdn": "/api/upload/content/91"}}], [], "audio")
    payload, specs = detach_project_media({"nodes": nodes, "edges": edges, "cover_url": "/api/upload/content/91"})
    assert len(specs) == 1 and specs[0].media_type == "audio"
    assert "/api/upload/content/91" not in str(payload)
    copied = restore_snapshot_resources(payload, {specs[0].logical_key: 102})
    assert copied["nodes"][0]["data"]["src"] == "/api/upload/content/102"


def test_share_request_cannot_override_owner_snapshot_destination_or_moderation():
    valid = {"source_project_key": "canvas-1", "idempotency_key": "share:test-key"}
    for field in ["user_id", "snapshot_payload", "requires_review", "destination", "status"]:
        with pytest.raises(ValidationError):
            CanvasShareRequest(**valid, **{field: "attacker"})
    with pytest.raises(ValidationError):
        CanvasShareRequest(**valid, project_type="unknown")


@pytest.fixture
def publication(monkeypatch):
    captured = ShowcaseCapturedSnapshot("canvas", "share-id", "Example", None, 1, {"nodes": [{"id": "a", "type": "text"}]})
    project = Row(id=1, status="pending", metadata={}, current_snapshot=None, current_snapshot_id=None,
                  is_featured=False, save=Mock(), published_at=None)
    monkeypatch.setattr(service.transaction, "atomic", lambda **kw: nullcontext())
    cursor = Mock()
    monkeypatch.setattr(service.connection, "cursor", lambda: nullcontext(cursor))
    adapter = Mock(capture_owned_project=Mock(return_value=captured))
    monkeypatch.setattr(service.ShowcaseService, "_adapter", lambda _: adapter)
    monkeypatch.setattr(service.ShowcaseMapper, "lock_or_create_project", lambda **kw: (project, True))
    monkeypatch.setattr(service.ShowcaseMapper, "next_snapshot_version", lambda _: 1)
    monkeypatch.setattr(service.ShowcaseMapper, "create_snapshot", lambda **kw: Row(id=11, **kw))
    monkeypatch.setattr(service.ShowcaseMapper, "get_project", lambda _: project)
    monkeypatch.setattr(service.ShowcaseService, "_serialize_project", lambda row: row)
    return project, captured, adapter


def test_text_only_share_still_waits_for_review(publication):
    project, _, adapter = publication
    request = CanvasShareRequest(source_project_key="owned", node_id="a", idempotency_key="share:new")
    service.ShowcaseService.publish(7, request, share=True)
    adapter.capture_owned_project.assert_called_once_with(7, "owned", share=True, node_id="a")
    assert project.status == "pending" and project.published_at is None
    assert project.metadata["publication_stage"] == "review_pending"
    assert project.metadata["requires_review"] is True
    assert project.metadata["share_scope"] == "node"


def test_resubmitting_approved_snapshot_requires_review_again(publication):
    project, captured, _ = publication
    project.current_snapshot = Row(id=11, snapshot_sha256=snapshot_sha256(captured.payload))
    project.current_snapshot_id = 11
    project.status = "published"
    project.is_featured = True
    project.metadata = {"publication_stage": "published", "requires_review": False}
    service.ShowcaseService.publish(7, CanvasShareRequest(source_project_key="owned", idempotency_key="share:again"), share=True)
    assert project.status == "pending" and project.published_at is None
    assert not project.is_featured
    assert project.metadata["publication_stage"] == "review_pending"


def test_share_retry_does_not_reopen_already_reviewed_submission(publication):
    project, _, _ = publication
    project.status = "published"
    project.current_snapshot_id = 11
    project.metadata = {"last_publish_idempotency_key": "share:retry", "requires_review": False}
    service.ShowcaseService.publish(7, CanvasShareRequest(source_project_key="owned", idempotency_key="share:retry"), share=True)
    assert project.status == "published"
    assert project.metadata["requires_review"] is False


def test_node_capture_owns_source_and_excludes_unrelated_resources(monkeypatch):
    row = Row(canvas_no="owned", title="Canvas", description="private project description", updated_at=None,
              schema_version=1, viewport={}, cover_url="/api/upload/content/99",
              nodes=[{"id": "a", "type": "image", "outputs": {"image_url": "/api/upload/content/1"}},
                     {"id": "b", "type": "video", "name": "Final", "outputs": {"video_url": "/api/upload/content/2"}},
                     {"id": "private", "outputs": {"image_url": "/api/upload/content/99"}}],
              edges=[{"id": "e", "source": "a", "target": "b"}])
    query = Mock()
    query.filter.return_value.exclude.return_value.first.return_value = row
    monkeypatch.setattr(adapters.Canvas, "objects", query)
    snapshot = adapters.CanvasAdapter().capture_owned_project(7, "owned", share=True, node_id="b")
    query.filter.assert_called_once_with(user_id=7, canvas_no="owned")
    assert snapshot.title == "Final"
    assert snapshot.payload["description"] is None
    assert {item.source_file_id for item in snapshot.resources} == {1, 2}
    cover = next(item for item in snapshot.resources if item.logical_key == snapshot.cover_logical_key)
    assert cover.source_file_id == 2 and cover.media_type == "video"


def test_approve_library_requires_name_and_records_destination(monkeypatch):
    project = Row(current_snapshot_id=1, metadata={"publication_stage": "review_pending", "requires_review": True},
                  published_at=None, status="pending", save=Mock())
    monkeypatch.setattr(service.transaction, "atomic", lambda: nullcontext())
    monkeypatch.setattr(service.ShowcaseService, "_require_admin", lambda _: None)
    monkeypatch.setattr(service.ShowcaseMapper, "get_project_for_moderation", lambda _: project)
    monkeypatch.setattr(service.ShowcaseService, "_serialize_admin", lambda row: row)
    with pytest.raises(BusinessException):
        service.ShowcaseService.moderate(1, "share", ShowcaseModerationRequest(action="approve", destination="library", library_name="   "))
    assert project.status == "pending"
    service.ShowcaseService.moderate(1, "share", ShowcaseModerationRequest(action="approve", destination="library", library_name="角色素材库"))
    assert project.status == "published"
    assert project.metadata["library_name"] == "角色素材库"
    assert project.metadata["moderation_audit"][-1]["destination"] == "library"


def test_approval_cannot_bypass_pending_resource_copy(monkeypatch):
    monkeypatch.setattr(service.transaction, "atomic", lambda: nullcontext())
    monkeypatch.setattr(service.ShowcaseService, "_require_admin", lambda _: None)
    monkeypatch.setattr(service.ShowcaseMapper, "get_project_for_moderation", lambda _: Row(current_snapshot_id=1, metadata={"publication_stage": "resources_pending"}))
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.moderate(1, "share", ShowcaseModerationRequest(action="approve"))
    assert error.value.status_code == 409


def test_stale_admin_review_cannot_approve_replaced_snapshot(monkeypatch):
    monkeypatch.setattr(service.transaction, "atomic", lambda: nullcontext())
    monkeypatch.setattr(service.ShowcaseService, "_require_admin", lambda _: None)
    monkeypatch.setattr(service.ShowcaseMapper, "get_project_for_moderation", lambda _: Row(current_snapshot=Row(version_no=2)))
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.moderate(1, "share", ShowcaseModerationRequest(action="approve", snapshot_version=1))
    assert error.value.status_code == 409


def test_ordinary_active_user_can_submit_but_not_choose_publication_state(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.controller import showcase_controller as controller
    monkeypatch.setattr(service.UserMapper, "get_user_by_id", lambda _: Row(status=1, role="user"))
    monkeypatch.setattr(controller.ShowcaseGuardService, "enforce", Mock())
    publish = Mock(return_value={"public_id": "shared", "status": "pending"})
    finalize = Mock(return_value={"public_id": "shared", "status": "pending"})
    monkeypatch.setattr(controller.ShowcaseService, "publish", publish)
    monkeypatch.setattr(controller.ShowcaseService, "finalize_publication", finalize)
    request = CanvasShareRequest(source_project_key="canvas-1", idempotency_key="share:ordinary")
    controller.submit_canvas_share.__wrapped__(request, 7)
    publish.assert_called_once_with(7, request, share=True)
    finalize.assert_called_once_with(7, "shared")
    monkeypatch.setattr(service.UserMapper, "get_user_by_id", lambda _: Row(status=0, role="user"))
    with pytest.raises(BusinessException):
        controller.submit_canvas_share.__wrapped__(request, 7)
    assert publish.call_count == 1


def test_resource_finalization_does_not_auto_publish_shared_snapshot(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import showcase_resource_service as resources
    project = Row(id=1, current_snapshot=Row(id=11), current_snapshot_id=11, status="pending", save=Mock(),
                  metadata={"pending_resources": [], "requires_review": True, "publication_stage": "resources_pending"})
    monkeypatch.setattr(resources.transaction, "atomic", lambda: nullcontext())
    monkeypatch.setattr(resources.ShowcaseMapper, "get_owned_project_for_update", lambda *args: project)
    monkeypatch.setattr(resources.ShowcaseMapper, "list_snapshot_resources", lambda _: [])
    assert resources.ShowcaseResourceService.materialize(7, "share") == 1
    assert project.status == "pending" and project.published_at is None
    assert project.metadata["publication_stage"] == "review_pending"


@pytest.mark.parametrize('ids', [[], [999], [8]])
def test_recipient_approval_rejects_empty_missing_or_disabled_users(monkeypatch, ids):
    project = Row(current_snapshot_id=1, metadata={'publication_stage': 'review_pending'}, status='pending')
    monkeypatch.setattr(service.transaction, 'atomic', lambda: nullcontext())
    monkeypatch.setattr(service.ShowcaseService, '_require_admin', lambda _: None)
    monkeypatch.setattr(service.ShowcaseMapper, 'get_project_for_moderation', lambda _: project)
    monkeypatch.setattr(service.UserMapper, 'get_user_by_id', lambda uid: Row(status=0) if uid == 8 else None)
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.moderate(1, 'share', ShowcaseModerationRequest(action='approve', destination='users', recipient_user_ids=ids))
    assert error.value.status_code == 422
    assert project.status == 'pending'


def test_recipient_approval_and_switch_to_square_clear_private_audience(monkeypatch):
    project = Row(current_snapshot_id=1, metadata={'publication_stage': 'review_pending'}, status='pending', published_at=None, is_featured=True, save=Mock())
    monkeypatch.setattr(service.transaction, 'atomic', lambda: nullcontext())
    monkeypatch.setattr(service.ShowcaseService, '_require_admin', lambda _: None)
    monkeypatch.setattr(service.ShowcaseMapper, 'get_project_for_moderation', lambda _: project)
    monkeypatch.setattr(service.ShowcaseService, '_serialize_admin', lambda row: row)
    monkeypatch.setattr(service.UserMapper, 'get_user_by_id', lambda uid: Row(status=1))
    service.ShowcaseService.moderate(1, 'share', ShowcaseModerationRequest(action='approve', destination='users', recipient_user_ids=[7, 8, 7]))
    assert project.status == 'published' and not project.is_featured
    assert project.metadata['recipient_user_ids'] == [7, 8]
    assert project.metadata['moderation_audit'][-1]['recipient_user_ids'] == [7, 8]
    with pytest.raises(BusinessException):
        service.ShowcaseService.moderate(1, 'share', ShowcaseModerationRequest(action='feature'))
    service.ShowcaseService.moderate(1, 'share', ShowcaseModerationRequest(action='approve', destination='square'))
    assert project.metadata['recipient_user_ids'] == []


def test_same_snapshot_resubmission_invalidates_old_review(monkeypatch):
    monkeypatch.setattr(service.transaction, 'atomic', lambda: nullcontext())
    monkeypatch.setattr(service.ShowcaseService, '_require_admin', lambda _: None)
    monkeypatch.setattr(service.ShowcaseMapper, 'get_project_for_moderation', lambda _: Row(current_snapshot=Row(version_no=1), metadata={'last_publish_idempotency_key': 'share:new'}))
    with pytest.raises(BusinessException) as error:
        service.ShowcaseService.moderate(1, 'share', ShowcaseModerationRequest(action='approve', snapshot_version=1, submission_key='share:old'))
    assert error.value.status_code == 409


@pytest.mark.parametrize('endpoint', ['detail', 'replay', 'remix'])
def test_all_content_entrypoints_use_authenticated_viewer(monkeypatch, endpoint):
    lookup = Mock(return_value=None)
    monkeypatch.setattr(service.ShowcaseMapper, 'get_public_project', lookup)
    with pytest.raises(BusinessException) as error:
        if endpoint == 'detail':
            service.ShowcaseService.get_public_project('private', 42)
        elif endpoint == 'replay':
            service.ShowcaseService.replay('private', 42)
        else:
            service.ShowcaseService.remix(42, 'private', Row())
    assert error.value.status_code == 404
    lookup.assert_called_once_with('private', 42)


def test_visibility_filters_are_applied_to_sql_before_pagination():
    # Compile real PostgreSQL JSONB predicates without connecting to a database.
    public_sql, public_args = service.ShowcaseMapper._public_query().query.sql_with_params()
    user_sql, user_args = service.ShowcaseMapper._public_query(viewer_id=42).query.sql_with_params()
    assert 'destination' in public_args and 'users' in str(public_args)
    assert 'recipient_user_ids' not in public_args
    assert 'recipient_user_ids' in user_args and 42 in user_args
    assert '@>' in user_sql and 'NOT' in public_sql


def test_recipient_ids_are_validated_and_never_accepted_from_submitter():
    for ids in [[0], [-1], list(range(1, 102))]:
        with pytest.raises(ValidationError):
            ShowcaseModerationRequest(action='approve', destination='users', recipient_user_ids=ids)
    with pytest.raises(ValidationError):
        CanvasShareRequest(source_project_key='p', idempotency_key='share:test', recipient_user_ids=[7])
