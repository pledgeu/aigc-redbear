import logging
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    reset_request_id,
    set_request_id,
)
from applications.hidata_backend.hidata_common_backend.src.utils.outbound_tracing import (
    trace_outbound_request,
    traced_headers,
)


def test_traced_headers_propagates_active_request_id() -> None:
    token = set_request_id("trace-stage-7")
    try:
        headers = traced_headers({"Accept": "application/json"})
    finally:
        reset_request_id(token)

    assert headers == {
        "Accept": "application/json",
        "X-Request-ID": "trace-stage-7",
    }


def test_traced_headers_preserves_explicit_request_id() -> None:
    token = set_request_id("context-trace")
    try:
        headers = traced_headers({"X-Request-ID": "explicit-trace"})
    finally:
        reset_request_id(token)

    assert headers["X-Request-ID"] == "explicit-trace"


def test_outbound_span_logs_target_and_failure(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="hidata.outbound"):
        with pytest.raises(RuntimeError):
            with trace_outbound_request(
                method="POST", target_service="hidata_aiend", path="/generate"
            ):
                raise RuntimeError("provider unavailable")

    records = [record for record in caplog.records if record.name == "hidata.outbound"]
    assert [record.message for record in records] == [
        "outbound_request_started",
        "outbound_request_failed",
    ]
    assert records[-1].target_service == "hidata_aiend"
    assert records[-1].target_path == "/generate"
    assert records[-1].error_type == "RuntimeError"


def test_outbound_span_logs_response_status_and_attempt(caplog) -> None:
    with caplog.at_level(logging.INFO, logger="hidata.outbound"):
        with trace_outbound_request(
            method="GET",
            target_service="hidata_common_backend",
            path="/health",
            attempt=2,
        ) as trace:
            trace.capture_response(SimpleNamespace(status_code=204))

    completed = next(
        record
        for record in caplog.records
        if record.message == "outbound_request_completed"
    )
    assert completed.status_code == 204
    assert completed.attempt == 2
