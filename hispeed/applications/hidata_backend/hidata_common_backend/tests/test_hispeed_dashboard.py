"""Dashboard reports, request filters and reversible console archive contracts."""
from datetime import datetime, timedelta, timezone as dt_timezone

import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import auth, environment, make_app
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.service import open_dashboard_service as reporting


PUBLIC = "/api/open/v1"
NOW = datetime(2026, 12, 4, 1, 0, tzinfo=dt_timezone.utc)


def test_supplier_aliases_are_one_customer_model_in_usage(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(reporting.timezone, 'now', lambda: NOW)
    path, _ = make_app(env, 'identity-report')
    record(env, path, suffix='old-seedance', model='dreamkey-seedance-2-5', points=10)
    record(env, path, suffix='new-seedance', model='doubao-seedance-2-5-260628', points=20)
    report = env.client.get(path+'/usage').json()
    assert report['model_count'] == 1 and report['charged_points'] == 30
    assert report['models'] == [{'model': 'doubao-seedance-2-5-260628', 'request_count': 2, 'charged_points': 30}]
    assert 'dreamkey' not in __import__('json').dumps(report).lower()


def record(env, path, *, suffix, model="image-v1", status="success", points=0, source="api", created=NOW):
    """Persist reports without dispatching or charging any inference."""
    task = GenerateTask.objects.create(task_id=f"GT-DASH-{suffix}", user=env.user, model=env.model,
        task_type="text_to_image", status=status, prompt="dashboard fixture", cost_point=points, quoted_point=900)
    row = OpenGeneration.objects.create(application_id=path.rsplit("/", 1)[-1], task=task,
        public_model=model, source=source, idempotency_digest=suffix, request_hash="fixture", snapshot={})
    OpenGeneration.objects.filter(pk=row.pk).update(created_at=created)
    GenerateTask.objects.filter(pk=task.pk).update(created_at=created)
    return task


def test_usage_actual_settlement_timezone_window_and_application_scope(environment, monkeypatch):
    env = environment
    path, key = make_app(env, "dashboard")
    other, _ = make_app(env, "other")
    monkeypatch.setattr(reporting.timezone, "now", lambda: NOW)
    record(env, path, suffix="IMAGE", points=26, created=NOW-timedelta(hours=2))
    record(env, path, suffix="VIDEO", model="retired-video", points=24,
           source="playground", created=NOW-timedelta(hours=10))
    record(env, path, suffix="FAILED", status="failed", created=NOW-timedelta(days=1))
    record(env, path, suffix="PENDING", status="pending")
    record(env, path, suffix="BEFORE", points=999, created=NOW-timedelta(days=30, microseconds=1))
    record(env, path, suffix="FUTURE", points=999, created=NOW+timedelta(seconds=1))
    record(env, other, suffix="OTHER-APP", points=999)

    response = env.external.get(PUBLIC+"/usage?days=30", headers=auth(key))
    assert response.status_code == 200, response.text
    report = response.json()
    assert {k: report[k] for k in ("request_count", "charged_points", "model_count",
        "succeeded_count", "failed_count", "active_count")} == {
        "request_count": 4, "charged_points": 50, "model_count": 2,
        "succeeded_count": 2, "failed_count": 1, "active_count": 1}
    assert report["timezone"] == "Asia/Shanghai" and report["period_days"] == 30
    # Old clients still receive the same top_models and rolling-window totals.
    assert report["top_models"] == report["models"] == [
        {"model": "image-v1", "request_count": 3, "charged_points": 26},
        {"model": "retired-video", "request_count": 1, "charged_points": 24}]
    daily = {day["date"]: day for day in report["daily"]}
    assert len(daily) == 31
    assert daily["2026-12-04"]["charged_points"] == 26
    assert daily["2026-12-03"]["charged_points"] == 24
    assert daily["2026-12-02"]["request_count"] == daily["2026-12-02"]["charged_points"] == 0
    assert sum(day["request_count"] for day in daily.values()) == report["request_count"]
    assert sum(day["charged_points"] for day in daily.values()) == report["charged_points"]
    for day in daily.values():
        assert sum(model["charged_points"] for model in day["models"]) == day["charged_points"]
    utc = env.client.get(path+"/usage?timezone=UTC").json()
    assert utc["charged_points"] == 50 and utc["request_count"] == 4
    assert next(d for d in utc["daily"] if d["date"] == "2026-12-04")["charged_points"] == 0


def test_usage_zero_periods_and_chart_other_models_do_not_lose_totals(environment, monkeypatch):
    env = environment
    path, key = make_app(env, "many-models")
    monkeypatch.setattr(reporting.timezone, "now", lambda: NOW)
    empty = env.external.get(PUBLIC+"/usage?days=7", headers=auth(key)).json()
    assert empty["request_count"] == empty["charged_points"] == empty["model_count"] == 0
    assert empty["models"] == empty["top_models"] == empty["chart_models"] == []
    assert len(empty["daily"]) == 8 and all(day["request_count"] == 0 for day in empty["daily"])
    for i in range(12):
        record(env, path, suffix=f"MODEL-{i}", model=f"m-{i:02d}", points=i+1)
    report = env.client.get(path+"/usage?days=90").json()
    assert report["period_days"] == 90 and len(report["daily"]) == 91
    assert len(report["top_models"]) == 10 and len(report["models"]) == 12
    assert report["chart_models"] == [f"m-{i:02d}" for i in range(8)] + ["__other__"]
    assert report["charged_points"] == sum(range(1,13))
    other = next(row for row in report["daily"][-1]["models"] if row["model"] == "__other__")
    assert other == {"model": "__other__", "request_count": 4, "charged_points": 9+10+11+12}


@pytest.mark.parametrize("query", ["days=0", "days=91", "days=bad", "timezone=Bad/Zone"])
def test_usage_rejects_invalid_periods_and_timezones(environment, query):
    path, _ = make_app(environment, "validation")
    assert environment.client.get(path+"/usage?"+query).status_code == 422


def test_request_filters_use_real_source_status_and_partial_id_with_scope(environment):
    env = environment
    path, key = make_app(env, "filters")
    other, _ = make_app(env, "other")
    image = record(env, path, suffix="IMAGE", points=26)
    record(env, path, suffix="VIDEO", model="video-v1", source="playground")
    record(env, path, suffix="FAILED", status="failed")
    record(env, other, suffix="OTHER-IMAGE")
    base = path+"/generations"
    full = env.client.get(base+"?archived=false").json()
    assert full["total"] == 3  # includes legacy snapshots without the archive key
    assert full["capabilities"] == {"source_filter": True, "task_search": True, "archive": True}
    assert env.client.get(base+"?source=api").json()["total"] == 2
    assert env.client.get(base+"?source=playground").json()["total"] == 1
    assert env.client.get(base+"?status=failed").json()["total"] == 1
    one = env.external.get(PUBLIC+"/generations?model=image-v1&status=succeeded&task_id=dash-image", headers=auth(key)).json()
    assert one["total"] == 1 and one["items"][0]["task_id"] == image.task_id
    assert env.client.get(base+"?limit=1&offset=1").json()["total"] == 3
    assert len(env.client.get(base+"?limit=1&offset=1").json()["items"]) == 1
    assert env.client.get(base+"?source=invalid").status_code == 422
    assert env.client.get(base+"?task_id=%25").status_code == 422


def test_console_archive_is_reversible_and_preserves_accounting_outputs_and_idempotency(environment):
    env = environment
    path, key = make_app(env, "archive")
    other, _ = make_app(env, "other")
    body = {"model": "image-v1", "prompt": "ceramic cup"}
    headers = {**auth(key), "Idempotency-Key": "dashboard-replay-01"}
    response = env.external.post(PUBLIC+"/generations", json=body, headers=headers)
    assert response.status_code == 202, response.text
    task_id = response.json()["task_id"]
    url = path+f"/generations/{task_id}/archive"
    assert env.client.post(url, json={"archived": True}).status_code == 409
    GenerateTask.objects.filter(task_id=task_id).update(status="success", cost_point=3)
    task = GenerateTask.objects.get(task_id=task_id)
    GenerateTaskOutput.objects.create(task=task, user=env.user, output_type="text", content="fixture")
    before = (list(PointTransaction.objects.values()), GenerateTask.objects.values().get(task_id=task_id),
              list(GenerateTaskOutput.objects.values()))
    env.wallet.refresh_from_db()
    balance = (env.wallet.balance, env.wallet.frozen_balance)
    report = env.client.get(path+"/usage").json()
    archived = env.client.post(url, json={"archived": True})
    assert archived.status_code == 200 and archived.json()["archived"] is True
    assert env.client.get(path+"/generations?archived=false").json()["total"] == 0
    assert env.client.get(path+"/generations?archived=true").json()["total"] == 1
    # Existing public clients keep their historical result and retry behavior.
    assert env.external.get(PUBLIC+"/generations", headers=auth(key)).json()["total"] == 1
    replay = env.external.post(PUBLIC+"/generations", json=body, headers=headers)
    assert replay.json()["task_id"] == task_id
    after = env.client.get(path+"/usage").json()
    for field in ("request_count", "charged_points", "models", "daily"):
        assert after[field] == report[field]
    assert before == (list(PointTransaction.objects.values()), GenerateTask.objects.values().get(task_id=task_id),
                      list(GenerateTaskOutput.objects.values()))
    env.wallet.refresh_from_db()
    assert balance == (env.wallet.balance, env.wallet.frozen_balance)
    assert env.client.post(other+f"/generations/{task_id}/archive", json={"archived": True}).status_code == 404
    assert env.external.post(url, json={"archived": True}, headers=auth(key)).status_code == 401
    assert env.external.post(PUBLIC+f"/generations/{task_id}/archive", json={"archived": True}, headers=auth(key)).status_code == 404
    assert env.client.post(url, json={"archived": "true"}).status_code == 422
    restored = env.client.post(url, json={"archived": False})
    assert restored.status_code == 200 and restored.json()["archived"] is False
    assert env.client.get(path+"/generations?archived=false").json()["total"] == 1
    assert env.client.get(path+"/generations?archived=true").json()["total"] == 0


def test_latest_models_publish_time_is_stable_through_metadata_edits(environment):
    env = environment
    path, _ = make_app(env, "latest")
    first = env.client.get("/api/developers/models").json()["items"][0]
    assert first["published_at"]
    env.publication.display_name = "Renamed without republishing"
    env.publication.save(update_fields=["display_name", "updated_at"])
    changed = env.client.get("/api/developers/models").json()["items"][0]
    assert changed["published_at"] == first["published_at"]


def test_history_batches_outputs_and_failure_metadata_without_changing_detail(environment):
    from django.db import connection
    from django.test.utils import CaptureQueriesContext
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as platform

    env = environment
    path, key = make_app(env, "read-page")
    other = User.objects.create(account="another-user")
    caller = platform.authenticate(key["secret"])
    for i in range(10):
        record(env, path, suffix=f"failed-{i}", status="failed")
        text = record(env, path, suffix=f"text-{i}", model="legacy-text")
        GenerateTask.objects.filter(pk=text.pk).update(task_type="text_to_text")
        for owner, content, order in [(other, "private", 0), (env.user, "second", 2), (env.user, text.task_id, 1)]:
            GenerateTaskOutput.objects.create(task=text, user=owner, content=content, output_type="text", sort_order=order)
    with CaptureQueriesContext(connection) as captured:
        page = platform.history(caller, limit=20, offset=0)
    selects = [q for q in captured if q["sql"].lstrip().upper().startswith("SELECT")]
    assert len(selects) <= 4
    assert page["total"] == len(page["items"]) == 20
    for item in page["items"]:
        expected = [] if item["status"] == "failed" else [{"content": item["task_id"]}, {"content": "second"}]
        assert item["text_outputs"] == expected
        assert item == platform.get(caller, item["task_id"])


def test_catalog_does_not_advertise_unusable_price_version(environment):
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublicationVersion

    row = environment.publication
    OpenModelPublicationVersion.objects.create(
        publication=row, version=row.active_version, model=row.model, snapshot={"retail_multiplier": "NaN"},
    )
    _, key = make_app(environment, "catalog")
    assert environment.external.get(PUBLIC + "/models", headers=auth(key)).json()["items"] == []
    assert environment.external.get(PUBLIC + "/models/" + row.public_id, headers=auth(key)).status_code == 404


def test_history_offset_outside_database_range_is_a_client_error(environment):
    env = environment
    path, key = make_app(env, "history-offset")
    record(env, path, suffix="EDGE")
    for client, endpoint, headers in ((env.external, PUBLIC, auth(key)), (env.client, path, {})):
        url = endpoint + "/generations"
        page = client.get(url, params={"offset": 2**63 - 1}, headers=headers)
        assert page.status_code == 200 and page.json()["items"] == [] and page.json()["total"] == 1
        assert client.get(url, params={"offset": 2**63}, headers=headers).status_code == 422
