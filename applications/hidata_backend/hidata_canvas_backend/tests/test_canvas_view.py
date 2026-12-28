"""Owner, revision and immutable snapshot checks for the editor's small writes."""

from unittest.mock import Mock

import pytest
from django.test.utils import CaptureQueriesContext
from pydantic import ValidationError

from applications.hidata_backend.hidata_canvas_backend.tests.test_canvas_save_consistency import (
    BusinessException,
    Canvas,
    CanvasContractService as Contract,
    CanvasMapper,
    CanvasRevision,
    canvas_db as canvas_db,
    save,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import (
    CanvasViewSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_revision_service import (
    CanvasRevisionService as History,
)


def view(doc, *, user=1, **overrides):
    body = dict(revision=doc.revision, title="  edited ", viewport={"zoom": 0.5}, selected_node_id="n")
    return Contract.save_view(
        user_id=user, canvas_id=doc.id, request=CanvasViewSchema.model_validate(body | overrides)
    )


def test_small_save_preserves_graph_and_restore_marker(canvas_db):
    save("initial")
    doc = Canvas.objects.get()
    assert Contract.get(user_id=1, canvas_id=doc.id)["save_view_supported"]
    Canvas.objects.update(metadata={"_history_restore": {"revision": 1}, "other": 42})
    original = Canvas.objects.get()
    with CaptureQueriesContext(canvas_db) as queries:
        ack = view(doc)
    assert ack == {"id": str(doc.id), "revision": 2, "save_view_supported": True}
    updates = [q["sql"] for q in queries if q["sql"].startswith("UPDATE")]
    assert len(updates) == 1 and '"nodes"' not in updates[0] and '"edges"' not in updates[0]
    head = Canvas.objects.get()
    assert (head.nodes, head.edges) == (original.nodes, original.edges)
    assert head.title == "edited" and head.viewport == {"zoom": 0.5}
    assert head.metadata == {**original.metadata, "selected_node_id": "n"}
    assert view(head) == ack
    assert CanvasRevision.objects.count() == 2
    row = CanvasRevision.objects.get(revision_no=2)
    assert row.document == CanvasMapper.build_revision_document(head)
    assert row.document_sha256 == CanvasMapper.revision_document_sha256(row.document)
    assert view(head, selected_node_id=None)["revision"] == 3
    assert Canvas.objects.get().metadata == original.metadata
    restored = History.restore(1, head.id, 1, 3, "restore-before-view")
    assert restored.title == original.title and restored.nodes == original.nodes


def test_unchanged_view_cannot_ack_another_revision_or_owner(canvas_db):
    save("initial")
    doc = Canvas.objects.get()
    view(doc)
    for user, expected in ((1, 409), (2, 404)):
        with pytest.raises(BusinessException) as exc:
            view(doc, user=user)
        assert exc.value.status_code == expected
    for bad in ({"nodes": []}, {"title": " "}, {"revision": True}, {"viewport": {"zoom": 999}}):
        with pytest.raises(ValidationError):
            view(doc, **bad)
    assert Canvas.objects.get().revision == CanvasRevision.objects.count() == 2


def test_view_and_snapshot_rollback_together(canvas_db, monkeypatch):
    save("initial")
    doc = Canvas.objects.get()
    monkeypatch.setattr(CanvasMapper, "_create_revision", Mock(side_effect=RuntimeError))
    with pytest.raises(RuntimeError):
        view(doc)
    assert Canvas.objects.get().title == "initial"
    assert Canvas.objects.get().revision == CanvasRevision.objects.count() == 1


def test_summary_projection_handles_legacy_rows_and_pagination(canvas_db):
    save("null")
    doc = Canvas.objects.get()
    original = CanvasRevision.objects.get().document
    original.pop("node_count")
    CanvasRevision.objects.update(document=original)
    view(doc)
    with CaptureQueriesContext(canvas_db) as queries:
        first = History.list(1, doc.id, limit=1)
    assert len(queries) == 2 and '"nodes"' not in queries[0]["sql"]
    assert first["head_revision"] == first["next_before"] == 2
    second = History.list(1, doc.id, before=first["next_before"], limit=1)
    assert second["next_before"] is None
    assert [(p["items"][0]["title"], p["items"][0]["node_count"]) for p in (first, second)] == [
        ("edited", 1), ("null", 1)
    ]
    with pytest.raises(BusinessException) as exc:
        History.list(2, doc.id)
    assert exc.value.status_code == 404
