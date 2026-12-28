"""Gateway measurement, privacy, stream completion and financial boundary tests."""
from datetime import UTC, datetime, timedelta
from io import BytesIO
import json
import logging
from types import SimpleNamespace

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import StreamingResponse

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_chat import chat_env, request_body, tick
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApiKey, OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_platform_service as native, open_chat_service as chat, inference_health as health, model_route_runtime)
from applications.hidata_backend.hidata_common_backend.src.utils import inference_metrics as meter, inference_rollup as rollup
from applications.hidata_backend.hidata_common_backend.src.controller.inference_route import InferenceRoute
from applications.hidata_backend.hidata_common_backend.src.controller.open_chat_controller import frame
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClientError

API = "/api/open/v1"


@pytest.fixture
def measurements(monkeypatch, caplog):
    monkeypatch.setenv("HISPEED_TELEMETRY", "1")
    caplog.set_level(logging.INFO, logger=meter.LOG.name)
    def read():
        return [json.loads(r.getMessage()[len(meter.PREFIX):]) for r in caplog.records if r.name == meter.LOG.name]
    return read


def test_auth_coalesces_writes_but_never_caches_access(environment):
    env = environment
    _, key = make_app(env, "last-used")
    with CaptureQueriesContext(connection) as trace:
        for _ in range(12):
            native.authenticate(key["secret"])
    writes = [q for q in trace if q["sql"].lstrip().startswith("UPDATE ")]
    assert len(writes) == 1
    assert "last_used_at" in writes[0]["sql"]
    credential = OpenApiKey.objects.get(pk=key["id"])
    assert credential.last_used_at is not None
    old = timezone.now() - timedelta(minutes=2)
    OpenApiKey.objects.update(last_used_at=old)
    native.authenticate(key["secret"])
    credential.refresh_from_db()
    assert credential.last_used_at > old
    OpenApiKey.objects.update(active=False)
    with pytest.raises(native.OpenError) as denied:
        native.authenticate(key["secret"])
    assert denied.value.status == 401


def test_logging_is_opt_in_and_telemetry_cannot_repeat_a_failed_call(environment, caplog, monkeypatch):
    monkeypatch.delenv("HISPEED_TELEMETRY", raising=False)
    caplog.set_level(logging.INFO, logger=meter.LOG.name)
    assert environment.external.get(API + "/generations").status_code == 401
    assert not [r for r in caplog.records if r.name == meter.LOG.name]
    calls = []
    @meter.measure("aiend", "generate")
    def generate():
        calls.append(True)
        raise AiendClientError("do not log this", "AIEND_READ_TIMEOUT", 502)
    def broken(*args):
        raise OSError("log unavailable")
    monkeypatch.setenv("HISPEED_TELEMETRY", "1")
    monkeypatch.setattr(meter.LOG, "info", broken)
    with pytest.raises(AiendClientError):
        generate()
    assert calls == [True]


def test_http_groups_are_finite_and_no_private_content_leaves_request(environment, measurements):
    env = environment
    _, key = make_app(env, "secret-app")
    response = env.external.post(API + "/generations", json={"model": "image-v1", "prompt": "private-input"},
                                 headers={**auth(key), "Idempotency-Key": "do-not-log-identity"})
    assert response.status_code == 202, response.text
    task = response.json()
    env.external.get(task["status_url"] + "?signature=private-signature", headers=auth(key))
    env.external.get(task["status_url"])
    records = measurements()
    assert not meter.ACTIVE.get()
    for text in [key["secret"], "do-not-log-identity", "private-input", "private-signature", task["task_id"], "image-v1"]:
        assert text not in str(records)
    assert any(m["operation"] == "quote" for m in records)
    assert any(m["operation"] == "admission" for m in records)
    http = [m for m in records if m["operation"] == "http"]
    assert http[-1]["outcome"] == "unauthorized"
    assert http[-2]["queries"] > 0 and http[-2]["route"] == "detail"
    assert http[-3]["route"] == "submit" and http[-3]["elapsed_ms"] >= http[-3]["headers_ms"]
    assert http[-3]["queries"] >= http[-3]["slow_queries"]


def test_chat_ignores_role_preamble_and_http_200_with_in_band_error_is_not_success(measurements):
    app = FastAPI()
    app.router.route_class = InferenceRoute

    @app.get("/chat/completions")
    def stream():
        def parts():
            yield frame({"choices": [{"delta": {"role": "assistant"}}]})
            assert meter.ACTIVE.get().ttft_ms is None
            yield frame({"choices": [{"delta": {"content": "private"}}]})
            yield frame({"error": {"message": "secret"}})
        return StreamingResponse(parts(), media_type="text/event-stream")

    with TestClient(app) as client:
        assert client.get("/chat/completions").status_code == 200
    event, = measurements()
    assert event["outcome"] == "failed" and 0 <= event["ttft_ms"] <= event["elapsed_ms"]
    assert event["label"] == "chat" and "private" not in str(event)


def test_chat_cost_receipt_only_yields_token_counts(chat_env, measurements):
    _, key, _, _ = chat_env
    caller = native.authenticate(key["secret"])
    chat.create(caller, chat.ChatRequest(**request_body()), "metrics-chat-paid")
    tick(OpenGeneration.objects.get().task)
    record, = [r for r in measurements() if r["operation"] == "stream"]
    assert record["completion_tokens"] == 2 and record["ttft_ms"] <= record["elapsed_ms"]
    assert not any(k in str(record) for k in ("Hello", "cost_rmb", "balance", "private"))


def test_worker_json_round_trip_without_duplicate_propagation(monkeypatch, capsys):
    from applications.hidata_backend.hidata_common_backend.src.config.celery_app import configure_worker_metrics

    logger = logging.Logger(meter.LOG.name, logging.INFO)
    monkeypatch.setattr(meter, "LOG", logger)
    monkeypatch.delenv("HISPEED_TELEMETRY", raising=False)
    configure_worker_metrics()
    assert not logger.handlers and logger.propagate
    monkeypatch.setenv("HISPEED_TELEMETRY", "1")
    configure_worker_metrics()
    configure_worker_metrics()
    assert not logger.propagate and len(logger.handlers) == 1
    now = datetime.now(UTC)
    meter.emit("worker", "delivery", "occupied", active_ms=500)
    report = rollup.aggregate(BytesIO(capsys.readouterr().err.encode()), start=now - timedelta(seconds=1),
                              end=now + timedelta(seconds=1), worker_slots=1)
    row, = report["series"]
    assert row["events"] == 1 and row["completed_busy_time_ratio"] == 0.25


@pytest.mark.parametrize("failed", [False, True])
def test_one_busy_interval_per_claim_even_on_failure(measurements, failed):
    from contextlib import nullcontext
    from applications.hidata_backend.hidata_common_backend.src.service import generation_heartbeat

    with pytest.raises(RuntimeError) if failed else nullcontext():
        with generation_heartbeat.execution_heartbeat(1, timezone.now(), time_limit=0):
            if failed:
                raise RuntimeError("synthetic failure")
    record, = measurements()
    assert (record["operation"], record["outcome"]) == ("worker", "occupied")
    assert record["active_ms"] >= 0


def test_rollup_rejects_untrusted_labels_and_unbounded_lines(measurements):
    for value in range(1, 101):
        meter.emit("http", "native", "ok", elapsed_ms=value, route="history", queries=2, secret="ignore")
    meter.emit("http", "tenant-1", "ok", elapsed_ms=0)
    meter.emit("stream", "chat", "ok", completion_tokens=42, elapsed_ms=2000)
    meter.emit("worker", "delivery", "occupied", active_ms=1200)
    assert len(measurements()) == 102
    now = datetime.now(UTC)
    lines = [json.dumps({"message": meter.PREFIX + json.dumps(item)}).encode() for item in measurements()]
    bad = {**measurements()[0], "label": "prompt"}
    data = b"\n".join([*lines, meter.PREFIX.encode() + json.dumps(bad).encode(), b"x" * 50000, b"unrelated"])
    result = rollup.aggregate(BytesIO(data), start=now - timedelta(seconds=30),
                              end=now + timedelta(seconds=30), worker_slots=2)
    assert result["rejected_lines"] == 2 and result["ignored_lines"] == 1
    assert "prompt" not in str(result) and "secret" not in str(result)
    http, stream, worker = result["series"]
    assert http["totals"]["queries"] == 200 and http["events"] == 100 and http["success_ratio"] == 1
    duration = http["durations"]["elapsed_ms"]
    assert duration["p50_upper_ms"] == 50 and duration["p95_upper_ms"] == duration["p99_upper_ms"] == 100
    assert stream["completion_tokens_per_stream_second"] == 21
    assert worker["completed_busy_time_ratio"] == 0.01


def test_cooldown_and_aiend_timeout_are_separate_from_http_status(measurements, monkeypatch):
    monkeypatch.setattr(model_route_runtime.redis_util, "ttl", lambda *_: 60)
    assert model_route_runtime.cooldown_remaining("ignored", "test", "private") == 60
    @meter.measure("aiend", "poll")
    def poll():
        raise AiendClientError("private", "AIEND_READ_TIMEOUT", 502)
    with pytest.raises(AiendClientError):
        poll()
    assert [r["outcome"] for r in measurements()] == ["blocked", "timeout"]
    assert "private" not in str(measurements())


def test_scoped_summary_groups_durations_without_exposing_content(environment):
    env = environment
    _, key = make_app(env, "scope")
    response = env.external.post(API + "/generations", json={"model": "image-v1", "prompt": "private"},
                                 headers=auth(key))
    assert response.status_code == 202
    task = OpenGeneration.objects.get().task
    now = timezone.now()
    assert health._active(now, 2)["pending"] == 1
    task.status, task.finished_at = "success", now
    task.result_summary = {"_open_timing": {"durations_ms": {"output_persistence_ms": 100, "user_input": 999},
                                            "events": {"task_committed_at": 200, "worker_started_at": 210}}}
    task.save()
    result = health._completed(now + timedelta(seconds=1), now - timedelta(hours=1))
    assert result["image"]["durations"]["queue_wait_ms"]["max_ms"] == 10
    assert result["image"]["durations"]["output_persistence_ms"]["sum_ms"] == 100
    assert "private" not in str(result) and "user_input" not in str(result)
    assert health._webhooks(now, now - timedelta(hours=1))["terminal_delivery_ratio"] is None
    with pytest.raises(RuntimeError):
        health.snapshot()


def test_financial_estimate_withheld_on_any_unresolved_difference():
    source = {"from": "start", "until_exclusive": "end", "issue_counts": {},
              "totals": {"customer_charge_cny_day": "0.10000000000000001",
                         "receipted_cost_cny_day": "0.04", "rule_cost_cny_day": "0.07"}}
    result = health.contribution(source)
    assert result["estimated_contribution_cny"] == "-0.00999999999999999"
    source["issue_counts"] = {"supplier_cost_missing_or_conflicting": 1}
    assert health.contribution(source)["estimated_contribution_cny"] is None
    assert health.contribution(source)["estimated_margin_ratio"] is None


def test_live_and_ready_probes_do_not_disclose_internal_failures(environment, monkeypatch):
    import importlib
    from applications.hidata_backend.hidata_common_backend.src.utils import logging_config
    monkeypatch.setattr(logging_config, "configure_logging", lambda *args: None)
    backend = importlib.import_module("backend")
    state = {"down": False}

    def ping():
        if state["down"]:
            raise RuntimeError("private-redis-address")
        return True
    monkeypatch.setattr(backend.redis_util, "ping", ping)
    monkeypatch.setattr(backend.redis_util, "close", lambda: None)
    with TestClient(backend.app) as client:
        assert client.get("/health").json() == {"status": "ok", "service": "hispeed"}
        assert client.get("/ready").status_code == 200
        state["down"] = True
        blocked = client.get("/ready")
        assert blocked.status_code == 503 and "private-redis-address" not in blocked.text
        assert blocked.headers["Cache-Control"] == "no-store" and client.get("/live").status_code == 200
        state["down"] = False
        backend.app.state.draining = True
        assert client.get("/ready").status_code == 503
        backend.app.state.draining = False
        assert client.get("/ready").status_code == 200


def test_cache_snapshot_never_discloses_addresses_or_invents_a_free_pool():
    def info(section):
        assert section == "clients"
        return {"connected_clients": 2, "maxclients": 10, "addr": "private"}
    assert health.cache_pressure(SimpleNamespace(info=info)) == {
        "server_clients": 2, "server_max_clients": 10, "server_connection_ratio": 0.2}
    with pytest.raises(ValueError):
        health.cache_pressure(SimpleNamespace(info=lambda section: {}))


def test_settled_stream_batches_preserve_individual_sse_events_and_unicode(monkeypatch):
    import asyncio
    import time
    from applications.hidata_backend.hidata_common_backend.src.controller import open_chat_controller as gateway

    async def connected():
        return False

    text = ["字🙂"] * 42 + ["长" * 9000, "last"]
    events = [{"choices": [{"index": 0, "delta": {"content": part},
                             "finish_reason": "stop" if i == len(text) - 1 else None}]}
              for i, part in enumerate(text)]
    request = SimpleNamespace(state=SimpleNamespace(open_chat_started=time.monotonic()), is_disconnected=connected)
    task = {"task_id": "GToffline", "model": "test"}
    result = {"id": "chatcmpl-GToffline", "object": "chat.completion",
              "choices": [{"index": 0, "message": {"role": "assistant", "content": "".join(text)}, "finish_reason": "stop"}],
              "hispeed_stream_complete": True, "hispeed_stream_events": len(text)}
    monkeypatch.setattr(chat, "get", lambda *args: {**task, "status": "succeeded",
                                                     "text_outputs": [{"content": json.dumps(result)}]})
    monkeypatch.setattr(chat, "events", lambda *args: events)
    monkeypatch.setattr(chat, "authorize_page", lambda *args: None)

    async def collect():
        return [chunk async for chunk in gateway.deltas(request, None, task, {}, {})]
    chunks = asyncio.run(collect())
    assert chunks[-1] == "data: [DONE]\n\n" and len(chunks) < len(text)
    assert all(chunk.count("data: ") <= gateway.REPLAY_FRAMES for chunk in chunks)
    assert all(len(chunk) <= gateway.REPLAY_CHARS or chunk.count("data: ") == 1 for chunk in chunks)
    data = [json.loads(line[6:])["choices"][0]["delta"]["content"] for line in "".join(chunks).splitlines()
            if line.startswith("data: {")]
    assert data == text
