from __future__ import annotations

import logging

from starlette.requests import Request

from applications.hidata_backend.hidata_common_backend.src.utils.logging_config import (
    reset_request_id,
    set_request_id,
)
from applications.hidata_backend.hidata_manage_backend.src.utils.admin_event_logger import (
    AdminLogIdentity,
    log_admin_operation,
)


class FakeAdminIdentity:
    user_id = 7
    account = "admin@example.com"
    username = "admin"
    role = "super_admin"


def test_log_admin_operation_includes_context_and_redacts_details(caplog) -> None:
    request = Request(
        {
            "type": "http",
            "method": "PATCH",
            "path": "/api/admin/users/1/password",
            "headers": [(b"user-agent", b"pytest")],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
            "scheme": "http",
            "query_string": b"",
        }
    )
    admin: AdminLogIdentity = FakeAdminIdentity()
    token = set_request_id("req-admin-event")

    try:
        with caplog.at_level(logging.INFO, logger="hidata.manage.admin_event"):
            log_admin_operation(
                admin=admin,
                request=request,
                action="user.password.reset",
                resource_type="user",
                resource_id="1",
                details={"new_password": "should-not-leak"},
            )
    finally:
        reset_request_id(token)

    record = caplog.records[0]
    assert record.getMessage() == "admin_operation_succeeded"
    assert record.request_id == "req-admin-event"
    assert record.admin_id == 7
    assert record.action == "user.password.reset"
    assert record.resource_type == "user"
    assert record.resource_id == "1"
    assert record.details == {"new_password": "***REDACTED***"}
