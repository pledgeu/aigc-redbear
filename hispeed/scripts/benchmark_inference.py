"""Bounded offline CPU/replay probe. No requests leave the process."""
import argparse
import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import runpy
import socket
from statistics import median
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BASE = "/api/open/v1"
CLIENTS = 100
EVENTS = 350


def reject_io(*args, **kwargs):
    raise AssertionError("Network or database access in offline probe")


def generate(n):
    for i in range(n):
        yield {"choices": [{"index": 0, "delta": {"content": "x"},
                            "finish_reason": "stop" if i == n - 1 else None}]}
    yield {"choices": [], "usage": {"cost_rmb": "0.01", "cost_currency": "CNY"}}


def consume_probe(worker):
    task = SimpleNamespace(task_id="GTbench", task_no="GTbench", params={}, prompt="test",
                           created_at=datetime.now(UTC))
    connection = SimpleNamespace(upstream_model="fixture")

    def publish(task_id, payload, *, total_bytes, event_count):
        return total_bytes + len(json.dumps(payload)), event_count + 1

    with patch.object(worker.aiend_client, "stream_chat", lambda *args: generate(4000)), \
            patch.object(worker.open_chat_events, "publish", publish):
        times = []
        for _ in range(6):
            start = perf_counter()
            output = worker.consume(task, connection, connection_snapshot={})
            times.append((perf_counter() - start) * 1000)
            assert len(json.loads(output["result"]["content"])["choices"][0]["message"]["content"]) == 4000
        return round(median(times[1:]), 2)


async def mixed_probe(clients=CLIENTS, *, submissions=False):
    import httpx
    from fastapi import FastAPI
    from applications.hidata_backend.hidata_common_backend.src.controller import open_platform_controller as api
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service as chat
    from applications.hidata_backend.hidata_common_backend.src.middleware.security import SecurityMiddleware

    app = FastAPI()
    app.add_middleware(SecurityMiddleware)
    app.include_router(api.public_router)
    app.dependency_overrides[api.by_key] = lambda: object()
    now = datetime.now(UTC)
    task = dict(task_id="GTbench", model="fixture", source="api", status_url=BASE + "/generations/GTbench",
                prompt="test", task_type="text_to_image", input_files=[], parameters={}, status="queued",
                quoted_points=1, charged_points=0, created_at=now, finished_at=None, outputs=[], error=None)
    frames = list(generate(EVENTS))[:-1]
    result = {"object": "chat.completion", "id": "chatcmpl-GTbench", "created": int(now.timestamp()),
              "choices": [{"message": {"role": "assistant", "content": "x" * EVENTS}, "finish_reason": "stop"}],
              "usage": {}}
    completed = dict(task, task_type="text_to_text", status="succeeded",
                     text_outputs=[{"content": json.dumps(result)}])
    body = {"model": "fixture", "messages": [{"role": "user", "content": "test"}], "stream": True}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://offline.test") as client:
        async def request(i):
            start = perf_counter()
            if submissions and i % 10 == 9:
                response = await client.post(BASE + "/generations", json={"model": "fixture", "prompt": "test"},
                    headers={"Idempotency-Key": f"offline-{i:04d}"})
                assert response.status_code == 202 and response.json()["task_id"] == "GTbench"
                correct = True
            elif i % 5:
                response = await client.get(task["status_url"])
                assert response.status_code == 200 and response.json()["status"] == "queued"
                correct = True
            else:
                response = await client.post(BASE + "/chat/completions", json=body)
                assert response.status_code == 200
                correct = response.text.count('"content":"x"') == EVENTS and response.text.endswith("data: [DONE]\n\n")
            return (perf_counter() - start) * 1000, correct

        with patch.object(api.service, "get", return_value=task), patch.object(api.service, "create", return_value=task), \
                patch.object(chat, "create", return_value=completed), \
                patch.object(chat, "get", return_value=completed), \
                patch.object(chat, "authorize_page", return_value=None, create=True), \
                patch.object(chat, "events", lambda task_id, offset: frames[offset:offset + 100]):
            await request(0)
            await request(1)
            if submissions:
                await request(9)
            samples = []
            drift = []
            loop = asyncio.get_running_loop()
            timer: asyncio.TimerHandle

            def sample_delay(expected):
                nonlocal timer
                drift.append(max(0, loop.time() - expected) * 1000)
                timer = loop.call_later(.02, sample_delay, loop.time() + .02)

            timer = loop.call_later(.02, sample_delay, loop.time() + .02)
            started = perf_counter()
            try:
                for _ in range(3):
                    samples.extend(await asyncio.wait_for(asyncio.gather(*(request(i) for i in range(clients))), 45))
            finally:
                timer.cancel()
            seconds = perf_counter() - started
            latency = sorted(t for t, _ in samples)
            posted = len(samples) // 10 if submissions else 0
            return {"clients": clients, "rounds": 3, "media_reads": len(samples) * 4 // 5 - posted,
                    "mock_submissions": posted, "wall_seconds": round(seconds, 4),
                    "asgi_requests_per_second": round(len(samples) / seconds, 2),
                    "max_loop_delay_ms": round(max(drift), 2) if drift else None,
                    "sse_replays": len(samples) // 5, "events_per_stream": EVENTS,
                    "incomplete": sum(not ok for _, ok in samples),
                    **{f"p{p}_ms": round(latency[len(latency) * p // 100 - 1], 2) for p in (50, 95, 99)}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, choices=(100, 1000), default=CLIENTS)
    parser.add_argument("--submissions", action="store_true",
                        help="Use 70%% reads, 20%% stream replays, 10%% synthetic accepted responses")
    args = parser.parse_args()
    offline = runpy.run_path(str(ROOT / "scripts/test.py"))["env"]
    os.environ.clear()
    os.environ.update(offline)
    sys.path.insert(0, str(ROOT))
    from django.db.backends.base.base import BaseDatabaseWrapper
    with patch.object(socket.socket, "connect", reject_io), patch.object(socket.socket, "connect_ex", reject_io), \
            patch.object(BaseDatabaseWrapper, "ensure_connection", reject_io):
        from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
        setup_django()
        from applications.hidata_backend.hidata_common_backend.src.service import open_chat_execution
        report = asyncio.run(mixed_probe(args.clients, submissions=args.submissions))
        report["worker_4000_events_median_ms"] = consume_probe(open_chat_execution)
        print(json.dumps(report, sort_keys=True))
        if report["incomplete"]:
            sys.exit(1)
