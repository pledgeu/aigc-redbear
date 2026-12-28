"""Run via pytest --noconftest in isolation. The fixture creates a temporary PostgreSQL socket."""
from datetime import date, datetime, timedelta
from decimal import Decimal
import os
from pathlib import Path
import runpy
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
import pytest

fixture = runpy.run_path(str(Path(__file__).resolve().parents[4] /
                             "deploy/releases/20261212-hispeed-commercial-runtime/test_admission_postgres.py"))
platform = fixture["platform"]


def test_hundred_billion_window_streams_without_writes(platform):
    from applications.hidata_backend.hidata_common_backend.src.service import hispeed_token_usage as usage
    from applications.hidata_backend.shared.providers import dreamkey

    owner = fixture["caller"](platform)
    second = fixture["caller"](platform)
    start = datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    end = start + timedelta(days=31)
    number = "task_no" if any(f.name == "task_no" for f in platform.GenerateTask._meta.fields) else "task_id"
    tokens = 100_000_000_000
    count = 2 * usage.BATCH + 1
    tasks, links = [], []
    for i in range(count + 3):
        value = tokens // count + int(i < tokens % count)
        receipt = {"provider_cost_cny": "0.00000001", "total_tokens": value}
        settlement = {"cost_source": "supplier_receipt", "provider_cost_cny": "0.00000001",
                      "usage": {"usage": receipt, "provider_metadata": {"secret": "private"}}}
        caller = second if i == count + 2 else owner
        finished = start if i == 0 else end - timedelta(microseconds=1)
        if i == count:
            finished = end
        if i == count + 1:
            finished = start - timedelta(microseconds=1)
        task = platform.GenerateTask(
            user_id=caller.user_id, task_type="text_to_video", status="success", cost_point=8, finished_at=finished,
            pricing_snapshot={"settlement_result": settlement}, **{number: "GT" + uuid4().hex})
        tasks.append(task)
        links.append(platform.OpenGeneration(task=task, application_id=caller.app_id,
            public_model=dreamkey.CODE if i % 2 else dreamkey.MODEL_ID, source="api",
            request_hash=uuid4().hex, idempotency_digest=uuid4().hex))
    platform.GenerateTask.objects.bulk_create(tasks, batch_size=200)
    platform.OpenGeneration.objects.bulk_create(links, batch_size=200)
    with CaptureQueriesContext(connection) as queries:
        result = usage.report(date(2026, 12, 15), monthly=True, account_id=owner.user_id)
    assert any("REPEATABLE READ, READ ONLY" in q["sql"] for q in queries)
    assert not any(q["sql"].startswith(("INSERT ", "UPDATE ", "DELETE ")) for q in queries)
    assert sum("FROM " in q["sql"] and "open_generations" in q["sql"] for q in queries) == 1
    assert result["from"] == start.isoformat() and result["until_exclusive"] == end.isoformat()
    assert not result["issue_counts"] and "private" not in str(result)
    assert list(result["models"]) == [dreamkey.MODEL_ID]
    model = result["models"][dreamkey.MODEL_ID]
    assert model["known_tokens"] == tokens and model["metered_tasks"] == count
    assert Decimal(model["receipted_cost_cny"]) == count * Decimal("0.00000001")
    assert model["charged_points"] == 8 * count
    assert usage.report(start.date(), monthly=True, account_id=owner.user_id)["models"] == result["models"]
    assert usage.report(start.date(), monthly=True)["models"][dreamkey.MODEL_ID]["metered_tasks"] == count + 1
    with transaction.atomic(), pytest.raises(RuntimeError):
        usage.report(start.date())


@pytest.mark.skipif(os.environ.get("HISPEED_USAGE_MILLION") != "1",
                    reason="Large isolated PostgreSQL sample requires HISPEED_USAGE_MILLION=1")
def test_million_synthetic_settlements(platform):
    """Opt in with HISPEED_USAGE_MILLION=1 and -s. No provider or worker timings."""
    from time import perf_counter

    from applications.hidata_backend.hidata_common_backend.src.service import hispeed_token_usage as usage
    from applications.hidata_backend.shared.providers import dreamkey

    assert connection.settings_dict["HOST"].startswith("/tmp/hs-admit-")
    owner = fixture["caller"](platform)
    stamp = datetime(2026, 2, 1, tzinfo=ZoneInfo("Asia/Shanghai"))
    with connection.cursor() as cursor:
        # One million compact synthetic receipts. Exclude media, history and WAL
        # from this accounting throughput check.
        for offset in range(0, 1_000_000, 25_000):
            cursor.execute("""
                WITH tasks AS (
                    INSERT INTO generate_tasks (task_id, user_id, task_type, status, progress,
                        params, input_files, result_summary, pricing_snapshot, quoted_point, cost_point,
                        dispatch_status, dispatch_attempts, submitted_at, finished_at, created_at, updated_at)
                    SELECT 'GT' || md5(i::text), %s, 'text_to_video', 'success', 100,
                        '{}', '[]', '{}', '{"settlement_result":{"cost_source":"supplier_receipt",
                        "provider_cost_cny":"4.55","usage":{"usage":{"provider_cost_cny":"4.55",
                        "total_tokens":100000}}}}', 700, 683, 'published', 1, %s,
                        %s::timestamptz + i * interval '2 seconds', %s, %s
                    FROM generate_series(%s, %s) i RETURNING id, task_id
                )
                INSERT INTO open_generations (id, application_id, task_id, public_model,
                    source, idempotency_digest, request_hash, snapshot, created_at)
                SELECT gen_random_uuid(), %s, id, %s, 'api', md5(task_id), md5(task_id), '{}', %s FROM tasks
            """, [owner.user_id, stamp, stamp, stamp, stamp, offset, offset + 24999,
                  owner.app_id, dreamkey.MODEL_ID, stamp])
        cursor.execute("ANALYZE generate_tasks")
        cursor.execute("ANALYZE open_generations")
    started = perf_counter()
    result = usage.report(stamp.date(), monthly=True, account_id=owner.user_id)
    elapsed = perf_counter() - started
    model = result["models"][dreamkey.MODEL_ID]
    assert not result["issue_counts"]
    assert model["known_tokens"] == 100_000_000_000 and model["metered_tasks"] == 1_000_000
    assert model["receipted_cost_cny"] == "4550000.00" and model["charged_points"] == 683_000_000
    print(f"Synthetic month, 1,000,000 settled tasks, 100,000,000,000 tokens, report_seconds={elapsed:.3f}")
