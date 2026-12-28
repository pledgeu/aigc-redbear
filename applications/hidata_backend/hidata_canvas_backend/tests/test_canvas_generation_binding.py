"""Cross-tab interleavings on real Canvas rows. Only the upstream GT is a fake."""

from unittest.mock import Mock

import pytest
from django.test.utils import CaptureQueriesContext

from applications.hidata_backend.hidata_canvas_backend.tests.test_canvas_save_consistency import (
    BusinessException,
    Canvas,
    CanvasContractService as Contract,
    CanvasMapper,
    CanvasRevision,
    CanvasWriteSchema,
    canvas_db as canvas_db,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import (
    CanvasRunRequestSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_generation_service import (
    CanvasGenerationService as Jobs,
    CommonBackendClient as Common,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_revision_service import (
    CanvasRevisionService as History,
)


def image(key="canvas-original", **fields):
    return {
        "id": "n", "type": "image", "status": "running",
        "inputs": {"prompt": "first"},
        "data": {"generationRequestKey": key} if key else {},
        **fields,
    }


def write(*nodes, previous=None, run=None):
    identity = {} if not previous else {"id": str(previous.id), "revision": previous.revision}
    if run:
        request = CanvasRunRequestSchema(node_id=run, nodes=list(nodes), **identity)
    else:
        request = CanvasWriteSchema(nodes=list(nodes), **identity)
    return Contract.upsert(user_id=1, request=request)


def run(doc, key="canvas-original"):
    return Jobs.run_node(
        user_id=1, canvas_id=doc.id, node_id="n", expected_revision=doc.revision,
        idempotency_key=key, access_token="local", csrf_cookie_token="", csrf_header_token="",
    )


def poll(monkeypatch, doc, *, task="GT-OLD", status="success", node="n", user=1):
    monkeypatch.setattr(Common, "get_generation_task", Mock(return_value={
        "task_id": task, "status": status,
        "params": {"canvas_context": {"canvas_id": doc.id, "node_id": node, "revision": doc.revision}},
        "outputs": [{"id": 91, "public_url": "/api/upload/content/91"}] if status == "success" else [],
        "submitted_at": "2026-12-13T00:00:00Z",
    }))
    return Jobs.get_node_task(user_id=user, task_id=task, access_token="local")


def test_late_receipt_preserves_new_submission_and_its_history(canvas_db, monkeypatch):
    first = write(image())

    def accept(**kwargs):
        if kwargs["idempotency_key"] == "canvas-original":
            second = write(image("canvas-next", inputs={"prompt": "second"}), previous=first)
            assert run(second, "canvas-next").task_id == "GT-NEW"
            return {"task_id": "GT-OLD", "status": "pending"}
        return {"task_id": "GT-NEW", "status": "pending"}

    upstream = Mock(side_effect=accept)
    monkeypatch.setattr(Common, "create_generation_task", upstream)
    late = run(first)
    assert late.task_id == "GT-OLD" and late.revision == 1
    assert upstream.call_count == 2
    assert poll(monkeypatch, first).status == "succeeded"  # Still readable in its own right.
    head = Contract.get(user_id=1, canvas_id=first.id)
    assert head["revision"] == CanvasRevision.objects.count() == 3
    node = head["nodes"][0]
    assert (node["taskId"], node["data"]["generationRequestKey"]) == ("GT-NEW", "canvas-next")
    assert node["inputs"]["prompt"] == "second" and node["outputUrl"] is None


@pytest.mark.parametrize("replacement", ["other-key", "restore", "deleted", "moved"])
def test_interleaved_edit_after_dispatch(canvas_db, monkeypatch, replacement):
    first = write(image())

    def accept(**kwargs):
        if replacement == "restore":
            History.restore(1, first.id, 1, 1, "restore-01")
        elif replacement == "other-key":
            write(image("canvas-next"), previous=first)
        elif replacement == "deleted":
            write(previous=first)
        else:
            write(image(x=987), previous=first)
        return {"task_id": "GT-OLD", "status": "pending"}

    upstream = Mock(side_effect=accept)
    monkeypatch.setattr(Common, "create_generation_task", upstream)
    assert run(first).task_id == "GT-OLD"
    head = Contract.get(user_id=1, canvas_id=first.id)
    if replacement == "moved":
        assert head["revision"] == 3
        assert head["nodes"][0]["x"] == 987
        assert head["nodes"][0]["taskId"] == "GT-OLD"
        assert poll(monkeypatch, first).revision == 4
        assert poll(monkeypatch, first).revision == 4
        assert Contract.get(user_id=1, canvas_id=first.id)["nodes"][0]["outputUrl"] == "/api/upload/content/91"
    else:
        assert head["revision"] == 2
        assert all(not n.get("taskId") for n in head["nodes"])
    upstream.assert_called_once()


def test_accepted_receipt_survives_write_contention_and_can_be_recovered(canvas_db, monkeypatch):
    first = write(image())
    upstream = Mock(return_value={"task_id": "GT-OLD", "status": "pending"})
    monkeypatch.setattr(Common, "create_generation_task", upstream)
    with monkeypatch.context() as controls:
        controls.setattr(CanvasMapper, "update_canvas_nodes", lambda **kwargs: 0)
        receipt = run(first)
    assert receipt.task_id == "GT-OLD" and receipt.revision == 1
    # No GET may invent a binding. A browser can persist the confirmed receipt.
    assert poll(monkeypatch, first).revision == 1
    write(image(taskId=receipt.task_id), previous=first)
    assert poll(monkeypatch, first).revision == 3
    upstream.assert_called_once()


def test_legacy_client_and_duplicate_receipt_do_not_dispatch_twice(canvas_db, monkeypatch):
    first = write(image(None))
    upstream = Mock(return_value={"task_id": "GT-OLD", "status": "pending"})
    monkeypatch.setattr(Common, "create_generation_task", upstream)
    assert run(first).revision == 2
    assert poll(monkeypatch, first, status="pending").status == "running"
    assert run(first).task_id == "GT-OLD"
    with pytest.raises(BusinessException) as exc:
        run(first, "different-key")
    assert exc.value.status_code == 409
    upstream.assert_called_once()


def test_terminal_read_cannot_revive_restored_or_unacknowledged_nodes(canvas_db, monkeypatch):
    first = write(image(None, status="idle"))
    active = write(image(taskId="GT-OLD", outputs={"task_id": "GT-OLD"}), previous=first)
    restored = History.restore(1, first.id, 1, active.revision, "restore-01")
    assert poll(monkeypatch, active).revision == 3
    assert Canvas.objects.get().nodes[0]["status"] == "idle"
    waiting = write(image("next-request"), previous=restored)
    assert poll(monkeypatch, active).revision == waiting.revision
    assert Canvas.objects.get().nodes[0]["data"]["generationRequestKey"] == "next-request"
    restored = History.restore(1, first.id, 2, waiting.revision, "restore-02")
    node = restored.nodes[0]
    assert node["status"] == "idle" and node["taskId"] is None
    assert "task_id" not in node and "task_id" not in node["outputs"]
    assert poll(monkeypatch, active).revision == restored.revision
    # A restored document must pass strict validation on subsequent edits.
    write(node, previous=restored)


def test_task_poll_checks_ownership_and_node_without_touching_history(canvas_db, monkeypatch):
    first = write(image(taskId="GT-OLD"))
    with CaptureQueriesContext(canvas_db) as queries:
        assert poll(monkeypatch, first, status="pending").status == "running"
    assert len(queries) == 1
    sql = queries[0]["sql"]
    assert '"edges"' not in sql and '"metadata"' not in sql
    for invalid in ({"user": 2}, {"node": "deleted"}):
        with pytest.raises(BusinessException) as exc:
            poll(monkeypatch, first, status="processing", **invalid)
        assert exc.value.status_code == 404
    assert CanvasRevision.objects.count() == 1


def test_partial_run_preserves_sibling_state_and_explicit_edits(canvas_db):
    first = write(
        image(taskId="GT-OLD", data={"generationRequestKey": "first", "promptDraft": "draft"}),
        image("second", id="second"),
    )
    abbreviated = {"id": "n", "type": "image", "x": 123, "inputs": {"prompt": "edited"}}
    second = write(abbreviated, image("second", id="second"), previous=first, run="second")
    sibling = second.nodes[0]
    assert sibling["taskId"] == "GT-OLD" and sibling["data"]["promptDraft"] == "draft"
    assert sibling["x"] == 123 and sibling["inputs"]["prompt"] == "edited"
    # An ordinary full edit must remain free to clear the task.
    assert write(abbreviated, previous=second).nodes[0]["taskId"] is None


def test_confirming_a_lost_receipt_conflict_does_not_drop_accepted_task(canvas_db, monkeypatch):
    first = write(image())
    monkeypatch.setattr(Common, "create_generation_task", Mock(return_value={"task_id": "GT-OLD"}))
    receipt = run(first)
    rejected = image(None, x=123, status="failed", data={"generationStage": "submission_rejected"})
    merged = write(rejected, previous=Canvas.objects.get())
    node = Contract.serialize(merged)["nodes"][0]
    assert node["taskId"] == receipt.task_id and node["status"] == "running"
    assert node["x"] == 123 and node["data"]["generationRequestKey"] == "canvas-original"


def test_completed_history_keeps_its_output_after_restore(canvas_db, monkeypatch):
    # Legacy snapshots can contain a terminal runtime beneath a running node.
    snapshot = write(image(runtime={
        "task_id": "GT-OLD", "status": "success",
        "outputs": [{"public_url": "/api/upload/content/9"}],
    }))
    restored = History.restore(1, snapshot.id, 1, 1, "restore-01")
    node = Contract.serialize(restored)["nodes"][0]
    assert node["status"] == "succeeded" and node["outputUrl"] == "/api/upload/content/9"
    assert poll(monkeypatch, snapshot).revision == 2
    assert Contract.get(user_id=1, canvas_id=snapshot.id)["nodes"][0]["outputUrl"] == node["outputUrl"]


def test_late_poll_cannot_replace_user_edit_to_completed_node(canvas_db, monkeypatch):
    doc = write(image(status="succeeded", taskId="GT-OLD", outputUrl="/api/upload/content/92"))
    assert poll(monkeypatch, doc).revision == 1
    assert Contract.get(user_id=1, canvas_id=doc.id)["nodes"][0]["outputUrl"] == "/api/upload/content/92"


def test_partial_run_refuses_to_mix_different_sibling_jobs(canvas_db):
    first = write(image(taskId="GT-OLD"), image("second", id="second"))
    with pytest.raises(BusinessException) as exc:
        write(image("canvas-changed"), image("second", id="second"), previous=first, run="second")
    assert exc.value.status_code == 409
    assert CanvasRevision.objects.count() == 1


def test_partial_run_rechecks_budget_after_retaining_omitted_state(canvas_db):
    payload = {f"row{i}": list(range(1000)) for i in range(11)}
    first = write(image(data=payload), image("second", id="second"))
    with pytest.raises(BusinessException) as exc:
        write(
            image(None), image("second", id="second", data=payload),
            previous=first, run="second",
        )
    assert exc.value.status_code == 422
    assert CanvasRevision.objects.count() == 1


def test_pre_fix_restore_alias_is_removed_on_read_and_next_write(canvas_db, monkeypatch):
    first = write(image(taskId="GT-OLD"), image(None, id="other", status="idle"))
    # Simulate an already-restored row from the previous release.
    nodes = Canvas.objects.get().nodes
    nodes[1]["task_id"] = None
    Canvas.objects.update(nodes=nodes)
    assert "task_id" not in Contract.get(user_id=1, canvas_id=first.id)["nodes"][1]
    assert poll(monkeypatch, first).revision == 2
    assert "task_id" not in Canvas.objects.get().nodes[1]


@pytest.mark.parametrize("manual", [True, False])
def test_manual_reconciliation_is_explicit_and_read_only(canvas_db, monkeypatch, manual):
    first = write(image(taskId="GT-OLD"))
    monkeypatch.setattr(Common, "get_generation_task", Mock(return_value={
        "task_id": "GT-OLD", "status": "pending", "reconciliation_manual_required": manual,
        "params": {"canvas_context": {"canvas_id": first.id, "node_id": "n"}},
        "error_code": "PROVIDER_RECONCILIATION_REQUIRED",
    }))
    response = Jobs.get_node_task(user_id=1, task_id="GT-OLD", access_token="local")
    assert response.status == "running" and response.task_id == "GT-OLD"
    assert response.generation_stage == ("reconciliation_required" if manual else "queued")
    assert response.reconciliation_manual_required is manual
    assert response.retry_after_ms == (60_000 if manual else None)
    assert CanvasRevision.objects.count() == 1
