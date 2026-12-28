from pathlib import Path

from dotenv import load_dotenv

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
setup_django()

from applications.hidata_backend.hidata_manage_backend.src.schema import (
    BackendTraceLogSchema,
)
from applications.hidata_backend.hidata_manage_backend.src.service.trace_log_service import (
    TraceLogService,
)


def test_trace_timeline_groups_events_by_request_id() -> None:
    request_id = "trace-service-test"
    TraceLogService.append(
        BackendTraceLogSchema(
            service="hidata_common_backend",
            logger="hidata.outbound",
            message="outbound_request_completed",
            request_id=request_id,
            status_code=200,
            target_service="hidata_aiend",
        )
    )
    TraceLogService.append(
        BackendTraceLogSchema(
            service="hidata_aiend",
            logger="hidata.request",
            message="request_completed",
            request_id=request_id,
            status_code=200,
        )
    )

    timeline = TraceLogService.timeline(request_id)

    assert timeline["total"] == 2
    assert {item["service"] for item in timeline["items"]} == {
        "hidata_common_backend",
        "hidata_aiend",
    }
    assert timeline["has_errors"] is False


def test_trace_timeline_has_mock_fallback() -> None:
    timeline = TraceLogService.timeline("missing-development-trace")

    assert timeline["total"] == 3
    assert all(item["mock"] is True for item in timeline["items"])
