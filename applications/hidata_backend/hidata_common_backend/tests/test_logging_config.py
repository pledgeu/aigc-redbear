from __future__ import annotations

import json
import logging

from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    JsonLogFormatter,
    current_request_id,
    redact,
    reset_request_id,
    set_request_id,
)


def test_redact_masks_nested_sensitive_fields() -> None:
    payload = {
        "authorization": "Bearer secret",
        "profile": {
            "name": "admin",
            "refresh_token": "refresh-secret",
            "items": [{"api_key": "key-secret"}],
        },
    }

    assert redact(payload) == {
        "authorization": "***REDACTED***",
        "profile": {
            "name": "admin",
            "refresh_token": "***REDACTED***",
            "items": [{"api_key": "***REDACTED***"}],
        },
    }


def test_json_formatter_includes_request_id_and_redacts_extra() -> None:
    token = set_request_id("req-test-1")
    try:
        record = logging.LogRecord(
            name="hidata.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="hello",
            args=(),
            exc_info=None,
        )
        record.password = "plain-secret"

        payload = json.loads(JsonLogFormatter().format(record))

        assert current_request_id() == "req-test-1"
        assert payload["request_id"] == "req-test-1"
        assert payload["message"] == "hello"
        assert payload["password"] == "***REDACTED***"
    finally:
        reset_request_id(token)


def test_access_log_omits_signed_query_before_formatting():
    from applications.shared.observability.logging_config import RequestContextFilter

    path = "/api/upload/provider-input/42"
    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
        ("test", "GET", path + "?sig=short-lived-secret", "1.1", 200), None,
    )
    assert RequestContextFilter().filter(record)
    assert record.getMessage() == f'test - "GET {path} HTTP/1.1" 200'
    assert "short-lived-secret" not in JsonLogFormatter().format(record)
