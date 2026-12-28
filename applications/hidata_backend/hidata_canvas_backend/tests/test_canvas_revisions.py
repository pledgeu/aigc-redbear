import copy
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_canvas_backend.src.main import app
from applications.hidata_backend.hidata_canvas_backend.src.service import (
    canvas_revision_service as module,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


def test_restore_sanitizes_pending_jobs_without_mutating_snapshot():
    original = {
        "nodes": [
            {
                "status": "running",
                "taskId": "paid-job",
                "data": {"uploadPending": True},
                "outputs": {"image_url": "/api/upload/content/2"},
            }
        ]
    }
    result = module.restorable_document(original)
    assert result["nodes"][0]["status"] == "idle"
    assert result["nodes"][0]["taskId"] is None
    assert result["nodes"][0]["outputs"] == original["nodes"][0]["outputs"]
    assert original["nodes"][0]["status"] == "running"


def test_openapi_history_is_independent_and_restore_requires_head_and_key():
    paths = app.openapi()["paths"]
    assert "/api/canvas/{canvas_id}/revisions" in paths
    operation = paths["/api/canvas/{canvas_id}/revisions/{revision}/restore"]["post"]
    assert any(
        p["name"] == "Idempotency-Key" and p["required"]
        for p in operation["parameters"]
    )
    assert not any("workflow" in name for name in paths)


@pytest.fixture
def fake_repo(monkeypatch):
    canvas = SimpleNamespace(
        id=11,
        user_id=7,
        revision=4,
        metadata={},
        nodes=[],
        edges=[],
        title="current",
        save=lambda **kwargs: None,
    )
    document = {
        "title": "old",
        "description": "",
        "schema_version": 1,
        "nodes": [{"id": "n", "status": "running"}],
        "edges": [],
        "viewport": {},
        "metadata": {},
        "cover_url": None,
    }
    rows = {2: SimpleNamespace(document=copy.deepcopy(document))}
    owned_calls = []

    def owned(user_id, canvas_id, lock=False):
        owned_calls.append((user_id, canvas_id, lock))
        if user_id != 7 or canvas_id != 11:
            raise BusinessException("not found", status_code=404)
        return canvas

    monkeypatch.setattr(module.CanvasRevisionService, "owned", staticmethod(owned))
    monkeypatch.setattr(module.transaction, "atomic", lambda: nullcontext())

    class Manager:
        def filter(self, **kwargs):
            return SimpleNamespace(first=lambda: rows.get(kwargs["revision_no"]))

    monkeypatch.setattr(module.CanvasRevision, "objects", Manager())
    snapshots = []
    monkeypatch.setattr(
        module.CanvasMapper,
        "_create_revision",
        lambda value, **kwargs: snapshots.append(copy.deepcopy(vars(value))),
    )
    monkeypatch.setattr(module.CanvasService, "_serialize_detail", lambda value: value)
    monkeypatch.setattr(
        module.CanvasService, "_invalidate_user_list_cache", lambda value: None
    )
    return canvas, snapshots, owned_calls


def test_restore_is_cas_and_same_key_retry_does_not_duplicate(fake_repo):
    canvas, snapshots, _ = fake_repo
    result = module.CanvasRevisionService.restore(7, 11, 2, 4, "restore-123")
    assert result.revision == 5 and result.title == "old"
    assert result.nodes[0]["status"] == "idle"
    assert len(snapshots) == 1
    module.CanvasRevisionService.restore(7, 11, 2, 4, "restore-123")
    assert canvas.revision == 5 and len(snapshots) == 1


def test_stale_head_and_key_reuse_rejected(fake_repo):
    canvas, snapshots, _ = fake_repo
    with pytest.raises(BusinessException):
        module.CanvasRevisionService.restore(7, 11, 2, 3, "restore-123")
    assert not snapshots
    canvas.metadata = {"_history_restore": {"key": "restore-123", "source": 9}}
    with pytest.raises(BusinessException):
        module.CanvasRevisionService.restore(7, 11, 2, 4, "restore-123")
    assert not snapshots


def test_other_owner_cannot_read_or_restore(fake_repo):
    _, snapshots, _ = fake_repo
    with pytest.raises(BusinessException):
        module.CanvasRevisionService.snapshot(99, 11, 2)
    with pytest.raises(BusinessException):
        module.CanvasRevisionService.restore(99, 11, 2, 4, "restore-123")
    assert not snapshots
