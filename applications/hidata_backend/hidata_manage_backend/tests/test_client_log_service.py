from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.schema import ClientLogSchema
from applications.hidata_backend.hidata_manage_backend.src.service.client_log_service import (
    ClientLogService,
)


def test_client_log_service_records_and_filters_frontend_logs():
    ClientLogService._records.clear()

    ClientLogService.append(
        ClientLogSchema(
            level="warn",
            service="hidata_manage_frontend",
            environment="development",
            event="frontend_request_rejected",
            request_id="web_test_request",
            page_path="/admin/system/logs",
            status_code=401,
        )
    )
    ClientLogService.append(
        ClientLogSchema(
            level="info",
            service="hidata_common_frontend",
            environment="development",
            event="route_transition",
            request_id="web_test_route",
            page_path="/home",
        )
    )

    result = ClientLogService.list_logs(
        service="hidata_manage_frontend",
        level="warn",
        keyword="rejected",
        limit=10,
        offset=0,
    )

    assert result["total"] == 1
    assert result["items"][0]["request_id"] == "web_test_request"
    assert result["summary"]["warnings"] == 1


def test_client_log_service_seed_records_keep_page_visible_without_live_logs():
    ClientLogService._records.clear()

    result = ClientLogService.list_logs(limit=10, offset=0)

    assert result["total"] >= 1
    assert result["summary"]["total"] >= 1
