"""Compare PostgreSQL polling to the hydrated ORM view. Run alone with --noconftest."""
from dataclasses import replace
from pathlib import Path
import runpy
from uuid import uuid4

from django.db import connection
from django.test.utils import CaptureQueriesContext
import pytest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[4] /
                             "deploy/releases/20261212-hispeed-commercial-runtime/test_admission_postgres.py"))
platform = fixture["platform"]


@pytest.fixture(scope="module", autouse=True)
def output_tables(platform):
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
    with connection.schema_editor() as editor:
        editor.create_model(File)
        editor.create_model(platform.GenerateTaskOutput)


def make_task(platform, caller, status, **fields):
    tasks = platform.tasks
    task = platform.GenerateTask.objects.create(
        user_id=caller.user_id, task_type="text_to_text", status=status, prompt="中文", cost_point=7, quoted_point=13,
        pricing_snapshot={"commercial": {"source": "hispeed_supplier_original"},
                          "settlement_result": {"capped_at_quote": True, "private": "x" * 16384}},
        **{tasks.NUMBER_FIELD: "GT" + uuid4().hex, **fields})
    platform.OpenGeneration.objects.create(
        task=task, application_id=caller.app_id, source="api", public_model="dreamkey-seedance-2-5",
        snapshot={"parameters": {"seconds": 1}, "input_files": [{"file_id": 8}], "_console_archived": True},
        idempotency_digest=uuid4().hex, request_hash=uuid4().hex)
    return task


def original(platform, caller, task):
    row = platform.reads.details(caller).get(task=task)
    return platform.reads.one(row, caller)


def test_poll_ownership_order_and_revocation(platform):
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File

    owner, other = fixture["caller"](platform), fixture["caller"](platform)
    task = make_task(platform, owner, "success")
    number = platform.tasks.number(task)
    for user_id, order in ((owner.user_id, 2), (owner.user_id, 1), (other.user_id, 0)):
        platform.GenerateTaskOutput.objects.create(
            task=task, user_id=user_id, output_type="text", sort_order=order, content=f"text-{order}")
    for user_id, kind, status in ((other.user_id, "image", 1), (owner.user_id, "audio", 1),
                                  (owner.user_id, "image", 0), (owner.user_id, "image", 1)):
        file = File.objects.create(user_id=user_id, file_type=kind, status=status, file_name="x", storage_path="test")
        platform.GenerateTaskOutput.objects.create(task=task, user_id=owner.user_id, file=file, output_type="image")
    platform.GenerateTaskOutput.objects.create(task=task, user_id=other.user_id, file=file, output_type="image")
    expected = original(platform, owner, task)
    with CaptureQueriesContext(connection) as queries:
        assert platform.get(owner, number) == expected
    assert len(queries) == 1
    assert [item["file_id"] for item in expected["outputs"]] == [file.pk]
    assert expected["text_outputs"] == [{"content": "text-1"}, {"content": "text-2"}]
    assert expected["billing"] == {"settled": True, "capped_at_quote": True}
    assert "private" not in str(expected)
    scope = platform.access.Scope(revision=1, mode="read", application=owner.app_id, models=[expected["model"]])
    assert platform.get(replace(owner, scope=scope), number) == expected
    for identity in (owner, replace(owner, scope=scope)):
        with CaptureQueriesContext(connection) as trace:
            assert platform.reads.download_file(identity, number, file.pk) == file
        assert len(trace) == 1
        assert "pricing_snapshot" not in trace[0]["sql"] and "result_summary" not in trace[0]["sql"]
    for bad_id in (2**63, -1, file.pk - 1):
        with pytest.raises(platform.OpenError) as error:
            platform.reads.download_file(owner, number, bad_id)
        assert error.value.status == 404
    denied = replace(owner, scope=scope.model_copy(update={"models": ["other"]}))
    for caller in (replace(owner, user_id=other.user_id), replace(owner, app_id=other.app_id), denied):
        with pytest.raises(platform.OpenError) as error:
            platform.get(caller, number)
        assert error.value.status == 404
        assert platform.history(caller, offset=0, limit=10)["total"] == 0
        with pytest.raises(platform.OpenError):
            platform.reads.download_file(caller, number, file.pk)
    File.objects.filter(pk=file.pk).update(status=0)
    with pytest.raises(platform.OpenError):
        platform.reads.download_file(owner, number, file.pk)
    assert platform.get(owner, number)["outputs"] == []
    platform.GenerateTask.objects.filter(pk=task.pk).update(status="cancelled", pricing_snapshot={})
    current = platform.get(owner, number)
    assert current == original(platform, owner, task)
    assert current["billing"] is None and current["text_outputs"] == []


def test_history_status_checkpoint_count_and_snapshot(platform):
    owner = fixture["caller"](platform)
    tasks = platform.tasks
    expected = {}
    for status, job in (("success", {}), ("failed", {}), ("cancelled", {}),
                        ("processing", {"reconciliation_required": True}),
                        ("pending", {"phase": "completed", tasks.RESULT_KEY: {}}),
                        ("pending", {"provider_task_id": "upstream", "reconciliation_manual_required": True})):
        task = make_task(platform, owner, status, **{tasks.JOB_FIELD: {tasks.JOB_KEY: job}})
        number = tasks.number(task)
        expected[number] = original(platform, owner, task)
        assert platform.get(owner, number) == expected[number]
    with CaptureQueriesContext(connection) as queries:
        page = platform.history(owner, limit=10, offset=0, archived=True)
    assert any("REPEATABLE READ, READ ONLY" in q["sql"] for q in queries)
    assert sum(q["sql"].startswith("SELECT") for q in queries) == 1
    assert page["total"] == 6
    assert {row["task_id"]: row for row in page["items"]} == expected
    for offset in (0, 2, 4, 8):
        assert platform.history(owner, limit=4, offset=offset) == {
            "total": 6, "items": page["items"][offset:offset + 4]}
    for item in page["items"]:
        with CaptureQueriesContext(connection) as trace:
            assert platform.history(owner, limit=1, offset=0, task_id=item["task_id"].lower()) == {
                "total": 1, "items": [item]}
        assert sum(q["sql"].startswith("SELECT") for q in trace) == 1
    assert platform.history(owner, limit=2, offset=1, task_id="gT") == {
        "total": 6, "items": page["items"][1:3]}
    assert platform.history(owner, limit=2, offset=0, task_id="GT_") == {"total": 0, "items": []}
    for status in ("running", "queued", "succeeded", "failed", "cancelled"):
        items = [item for item in page["items"] if item["status"] == status]
        assert platform.history(owner, limit=10, offset=0, status=status) == {"items": items, "total": len(items)}


def test_history_offset_boundary_and_filtered_fallback(platform):
    owner = fixture["caller"](platform)
    task = make_task(platform, owner, "success")
    assert platform.history(owner, offset=0, limit=2, archived=False)["items"] == []
    for filters in ({}, {"task_id": platform.tasks.number(task)}, {"source": "api"}):
        assert platform.history(owner, limit=100, offset=2**63 - 1, **filters) == {"items": [], "total": 1}
        with CaptureQueriesContext(connection) as queries, pytest.raises(platform.OpenError) as error:
            platform.history(owner, limit=100, offset=2**63, **filters)
        assert error.value.status == 422
        assert not any(q["sql"].startswith("SELECT") for q in queries)


def test_concurrent_owners_and_legacy_model_error(platform):
    from concurrent.futures import ThreadPoolExecutor
    from django.db import connections
    from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider

    provider = AiProvider.objects.create(code="dreamkey", name="test")
    model = AiModel.objects.create(provider=provider, code="dreamkey-seedance-2-5", name="test", model_type="video")
    pairs = []
    for _ in range(6):
        caller = replace(fixture["caller"](platform), key_id=uuid4())
        task = make_task(platform, caller, "failed", model=model, error_message="供应商余额不足 private")
        expected = original(platform, caller, task)
        assert expected["error"]["code"] == "PROVIDER_BALANCE_INSUFFICIENT"
        pairs.append((caller, expected))

    def check(caller, expected):
        try:
            for _ in range(8):
                assert platform.get(caller, expected["task_id"]) == expected
                assert platform.history(caller, limit=5, offset=0, archived=True, status="failed") == {
                    "items": [expected], "total": 1}
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(check, caller, item) for caller, item in pairs]
        for future in futures:
            future.result(timeout=10)
