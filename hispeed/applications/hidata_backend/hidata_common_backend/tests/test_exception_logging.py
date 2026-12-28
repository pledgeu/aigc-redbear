from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

from starlette.requests import Request

from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
    business_exception_handler,
)
from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    reset_request_id,
    set_request_id,
)


def _request(path: str = "/api/test") -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": path,
            "route": SimpleNamespace(path=path),
            "headers": [(b"user-agent", b"pytest")],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
            "scheme": "http",
            "query_string": b"",
        }
    )


def test_business_exception_handler_logs_request_context(caplog) -> None:
    token = set_request_id("req-common-business")
    try:
        with caplog.at_level(logging.WARNING, logger="hidata.common.exception"):
            response = asyncio.run(
                business_exception_handler(
                    _request("/api/common/demo"),
                    BusinessException("demo failed", status_code=409, code=100409),
                )
            )
    finally:
        reset_request_id(token)

    assert response.status_code == 409
    record = caplog.records[0]
    assert record.getMessage() == "business_exception"
    assert record.request_id == "req-common-business"
    assert record.status_code == 409
    assert record.error_code == 100409
    assert record.request_path == "/api/common/demo"
    assert not hasattr(record, "client_ip") and not hasattr(record, "detail")
