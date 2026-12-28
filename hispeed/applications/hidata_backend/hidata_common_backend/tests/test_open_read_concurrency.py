"""Concurrency, authorization and bounded telemetry for read-heavy API paths."""
import asyncio
from dataclasses import replace
import json
import logging
from threading import Event
from uuid import uuid4

from anyio.to_thread import current_default_thread_limiter
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth, api
from applications.hidata_backend.hidata_common_backend.src.utils import inference_metrics as meter


def test_catalog_shares_only_queued_reads_for_the_same_key_and_scope(monkeypatch):
    caller = api.service.Caller(1, uuid4(), uuid4(), uuid4())
    scope = api.service.access.Scope(application=caller.app_id, mode="read", models=["one"], revision=1)
    restricted = replace(caller, scope=scope)
    other = replace(caller, key_id=uuid4())
    calls = []

    def render(identity):
        calls.append(identity)
        return identity.key_id, identity.scope

    monkeypatch.setattr(api, "_model_list", render)

    async def exercise():
        limiter = current_default_thread_limiter()
        limiter.total_tokens = 1
        async with limiter:
            waiting = [asyncio.create_task(api._queued_catalog(identity)) for identity in
                       (caller, caller, caller, restricted, other)]
            await asyncio.sleep(0)
            assert len(api._waiting_catalogs) == 3 and not calls
            waiting[0].cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting[0]
        assert await asyncio.gather(*waiting[1:]) == [
            (caller.key_id, None), (caller.key_id, None), (caller.key_id, scope), (other.key_id, None)]
        assert len(calls) == 3 and not api._waiting_catalogs
        await api._queued_catalog(caller)
        assert len(calls) == 4

    asyncio.run(exercise())


def test_catalog_after_read_started_never_uses_earlier_result(monkeypatch):
    caller = api.service.Caller(1, uuid4(), uuid4())
    started, release = Event(), Event()

    def render(_):
        if started.is_set():
            return "changed"
        started.set()
        assert release.wait(5)
        return "initial"

    monkeypatch.setattr(api, "_model_list", render)

    async def exercise():
        first = asyncio.create_task(api._queued_catalog(caller))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            assert await asyncio.wait_for(api._queued_catalog(caller), timeout=3) == "changed"
        finally:
            release.set()
        assert await first == "initial"
        assert not api._waiting_catalogs

    asyncio.run(exercise())


def test_poll_auth_precedence_and_timing(environment, monkeypatch, caplog):
    path, key = make_app(environment, "poll")
    prefix = "/api/open/v1/generations/"
    invalid = prefix + "a" * 65
    client = environment.external
    denied = client.get(invalid)
    assert denied.status_code == 401 and denied.headers["www-authenticate"] == "Bearer"
    assert client.get(invalid, headers=auth(key)).status_code == 422
    monkeypatch.setenv("HISPEED_TELEMETRY", "1")
    caplog.set_level(logging.INFO, logger=meter.LOG.name)
    assert client.get(prefix + "private-task", headers=auth(key)).status_code == 404
    assert environment.client.get(path + "/generations/private-task").status_code == 404
    rows = [json.loads(record.getMessage().removeprefix(meter.PREFIX)) for record in caplog.records
            if record.name == meter.LOG.name]
    assert [row["label"] for row in rows] == ["native", "console"]
    for row in rows:
        assert row["route"] == "detail"
        assert 0 <= row["dispatch_ms"] < row["elapsed_ms"]
        assert row["sql_ms"] <= row["active_ms"] <= row["elapsed_ms"]
        assert "private-task" not in str(row) and key["secret"] not in str(row)
