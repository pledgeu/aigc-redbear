"""Exercise the Canvas write contract, including the transaction boundary."""

import pytest
from django.db import connections, transaction
from django.db.backends.sqlite3.base import DatabaseWrapper
from django.test.utils import CaptureQueriesContext

from applications.hidata_backend.hidata_canvas_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_canvas_backend.src.mapper.canvas_mapper import (  # noqa: E402
    CanvasMapper,
)
from applications.hidata_backend.hidata_canvas_backend.src.model.canvas_model import (  # noqa: E402
    Canvas,
    CanvasRevision,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.canvas_contract_schema import (  # noqa: E402
    CanvasWriteSchema,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_contract_service import (  # noqa: E402
    CanvasContractService,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_service import (  # noqa: E402
    CanvasService,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (  # noqa: E402
    BusinessException,
)

_connect_sqlite = DatabaseWrapper.ensure_connection


@pytest.fixture
def canvas_db(monkeypatch):
    settings = dict(connections["default"].settings_dict)
    settings.update(
        ENGINE="django.db.backends.sqlite3", NAME=":memory:", OPTIONS={}, TIME_ZONE=None
    )
    db = DatabaseWrapper(settings, alias="default")
    # Only this temporary in-memory connection can bypass the offline guard.
    monkeypatch.setattr(db, "ensure_connection", lambda: _connect_sqlite(db))
    monkeypatch.setattr(connections._connections, "default", db)
    monkeypatch.setattr(CanvasService, "_invalidate_user_list_cache", lambda _: None)
    try:
        with db.schema_editor() as editor:
            for model in (Canvas, CanvasRevision):
                table = model._meta.db_table.split(".")[-1].strip('"')
                monkeypatch.setattr(model._meta, "db_table", table)
                editor.create_model(model)
        yield db
    finally:
        db.close()


def save(title, *, user=1, **identity):
    # Unmodified browser payload with the original numeric-string ID.
    request = CanvasWriteSchema.model_validate(
        {
            "title": title,
            "nodes": [{"id": "n", "type": "text", "inputs": {"prompt": title}}],
            "edges": [],
            "viewport": {"zoom": 1, "x": 10},
            **identity,
        }
    )
    document = CanvasContractService.upsert(user_id=user, request=request)
    return CanvasContractService.serialize(document)


def test_receipt_returns_its_commit_even_if_next_tab_writes_immediately(
    canvas_db, monkeypatch
):
    canvas_id = str(save("first")["id"])
    record = CanvasMapper._create_revision

    def record_then_race(canvas, **kwargs):
        result = record(canvas, **kwargs)
        if canvas.revision == 2:
            transaction.on_commit(lambda: save("third", id=canvas_id, revision=2))
        return result

    monkeypatch.setattr(CanvasMapper, "_create_revision", record_then_race)
    receipt = save("second", id=canvas_id, revision=1)
    assert Canvas.objects.get().revision == 3
    history = CanvasRevision.objects.order_by("revision_no")
    assert [(r.revision_no, r.document["title"]) for r in history] == [
        (1, "first"), (2, "second"), (3, "third")
    ]
    assert (receipt["revision"], receipt["title"]) == (2, "second")
    assert receipt["nodes"][0]["inputs"]["prompt"] == "second"


def test_created_identity_can_only_acknowledge_its_own_content(canvas_db):
    identity = {"client_id": "canvas-browser-id"}
    original = save("first", **identity)
    retry = save("first", **identity)
    assert (retry["id"], retry["revision"]) == (original["id"], 1)
    with pytest.raises(BusinessException) as exc:
        save("edited after lost response", **identity)
    assert exc.value.status_code == 409
    assert CanvasRevision.objects.count() == Canvas.objects.count() == 1
    Canvas.objects.update(status=Canvas.STATUS_DELETED)
    with pytest.raises(BusinessException) as exc:
        save("first", **identity)
    assert exc.value.status_code == 409
    assert save("other", user=2, **identity)["id"] != original["id"]


def test_expected_revision_is_required_and_owner_scoped(canvas_db):
    canvas_id = str(save("first")["id"])
    with pytest.raises(BusinessException) as exc:
        save("no version", id=canvas_id)
    assert exc.value.status_code == 422
    with pytest.raises(BusinessException) as exc:
        save("other user", user=2, id=canvas_id, revision=1)
    assert exc.value.status_code == 404
    receipt = save("second", id=canvas_id, revision=1)
    assert receipt["revision"] == 2
    assert save("second", id=canvas_id, revision=1)["revision"] == 2
    with pytest.raises(BusinessException) as exc:
        save("stale", id=canvas_id, revision=1)
    assert exc.value.status_code == 409
    assert CanvasRevision.objects.count() == 2


def test_snapshot_failure_rolls_back_head(canvas_db, monkeypatch):
    canvas_id = str(save("first")["id"])

    def fail(*args, **kwargs):
        raise RuntimeError("revision unavailable")

    monkeypatch.setattr(CanvasMapper, "_create_revision", fail)
    with pytest.raises(RuntimeError, match="revision unavailable"):
        save("unacknowledged", id=canvas_id, revision=1)
    head = Canvas.objects.get()
    assert head.title == "first" and head.revision == 1
    assert CanvasRevision.objects.count() == 1


def test_autosave_does_not_open_or_reread_the_document(canvas_db):
    canvas_id = str(save("first")["id"])
    with CaptureQueriesContext(canvas_db) as query_log:
        save("second", id=canvas_id, revision=1)
    operations = [q["sql"].split()[0] for q in query_log]
    assert operations.count("SELECT") == 2
    assert operations.count("UPDATE") == 1
    assert operations.count("INSERT") == 1


def test_500_node_graph_round_trips_without_counting_generated_defaults(canvas_db):
    document = {
        "nodes": [
            {"id": f"n{i}", "type": "text", "inputs": {"prompt": f"node {i}"}}
            for i in range(500)
        ],
        "edges": [
            {"id": f"e{i}", "source": f"n{i}", "target": f"n{i + 1}"}
            for i in range(499)
        ],
    }
    created = CanvasContractService.upsert(
        user_id=1, request=CanvasWriteSchema.model_validate(document)
    )
    document.update(id=str(created.id), revision=1, title="updated")
    updated = CanvasContractService.upsert(
        user_id=1, request=CanvasWriteSchema.model_validate(document)
    )
    received = CanvasContractService.get(user_id=1, canvas_id=updated.id)
    assert received["revision"] == 2
    assert len(received["nodes"]) == 500 and len(received["edges"]) == 499
    assert received["nodes"][-1]["inputs"]["prompt"] == "node 499"
    assert received["nodes"][-1]["outputPorts"] == []


def test_user_supplied_json_still_has_an_aggregate_budget(canvas_db):
    request = CanvasWriteSchema(
        nodes=[
            {"id": f"n{i}", "type": "text", "data": {"points": list(range(1000))}}
            for i in range(21)
        ]
    )
    with pytest.raises(BusinessException) as exc:
        CanvasContractService.upsert(user_id=1, request=request)
    assert exc.value.status_code == 422
    assert not Canvas.objects.exists()

def test_browser_image_graph_and_recovered_defaults_round_trip(canvas_db):
    # Real editor shape, including defaults sent by a previously open tab.
    config = {
        "model": "Image2.5", "ratio": "1:1", "resolution": "2k", "imageEditMode": "generate",
        "generation_mode": "omni_reference", "generation_mode_manual": True,
        "generate_audio": False, "duration": 5, "frame_rate": 24, "voice": "中文女声",
        "speaker": "zh_female_vv_uranus_bigtts", "sample_rate": 24000, "bit_rate": 64000,
        "speed": 1, "volume": 1, "pitch": 0, "ttsSpeed": 1, "ttsTone": 0, "ttsVolume": 1,
        "ttsPitch": 0, "ttsIntensity": 0, "ttsTimbre": 0, "voice_prompt": "", "emotion": "",
    }
    nodes = [{
        "id": f"n{i}", "type": "image", "name": f"Audit {i}", "x": 400*i, "y": 100,
        "inputPorts": ["prompt", "reference_images"], "outputPorts": ["image_url", "cdn", "reference_images", "output"],
        "status": "idle", "outputUrl": "", "outputText": "", "taskId": "", "config": config.copy(),
        "data": {"promptDraft": "audit", "skillModelManual": True}, "inputs": {"prompt": "audit"}, "outputs": {},
    } for i in range(500)]
    edges = [{"id": f"e{i}", "source": f"n{i}", "target": f"n{i+1}",
              "sourceOutput": "image_url", "targetInput": "reference_images"} for i in range(499)]
    created = CanvasContractService.upsert(user_id=1, request=CanvasWriteSchema(nodes=nodes, edges=edges))
    for node in nodes:
        node["config"].update(ark_portrait_mode="none", ark_virtual_human_asset_ids=[])
    request = CanvasWriteSchema(id=created.id, revision=1, title="recovered", nodes=nodes, edges=edges)
    CanvasContractService.upsert(user_id=1, request=request)
    head = CanvasContractService.get(user_id=1, canvas_id=created.id)
    assert (head["title"], head["revision"], len(head["edges"])) == ("recovered", 2, 499)
    assert head["nodes"][-1]["config"] == nodes[-1]["config"]
    for node in nodes:
        node["data"]["points"] = list(range(140))
    over_limit = CanvasWriteSchema(id=created.id, revision=2, nodes=nodes, edges=edges)
    with pytest.raises(BusinessException) as exc:
        CanvasContractService.upsert(user_id=1, request=over_limit)
    assert exc.value.status_code == 422
    assert CanvasRevision.objects.count() == 2
