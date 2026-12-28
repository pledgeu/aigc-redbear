from pathlib import Path
from uuid import uuid4

from applications.hidata_backend.hidata_canvas_backend.src.client.storage_function_client import (
    storage_function_client,
)
from applications.hidata_backend.hidata_canvas_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_canvas_backend.src.schema.integration_schema import (
    IntegrationRoundtripRequest,
    IntegrationRoundtripResponse,
    IntegrationStatusResponse,
)
from applications.hidata_backend.hidata_canvas_backend.src.service.canvas_ai_execution_service import (
    canvas_ai_execution_service,
)
from applications.hidata_backend.hidata_canvas_backend.src.utils.exception import (
    BusinessException,
)


class IntegrationService:
    @staticmethod
    def _ensure_enabled() -> None:
        if not settings.INTEGRATION_MOCK_ENABLED:
            raise BusinessException("Canvas 联调诊断未启用", status_code=404)

    @classmethod
    def status(cls) -> IntegrationStatusResponse:
        cls._ensure_enabled()
        storage = storage_function_client.invoke("health", {})
        return IntegrationStatusResponse(
            chain="hidata_canvas_frontend -> hidata_canvas_backend -> hidata_aiend",
            status="ok" if storage.get("status") == "ok" else "degraded",
            components=[
                {"name": "hidata_canvas_backend", "status": "ok", "port": 8002},
                {
                    "name": "hidata_common_backend",
                    "status": "ok",
                    "port": 8001,
                    "mode": "identity authority / local JWT verification",
                },
                {"name": "hidata_aiend", "status": "ok", "port": 8000},
                {
                    "name": "aliyun_fc_oss_transfer",
                    "status": storage.get("status", "unavailable"),
                    "mode": storage.get("mode", "production"),
                },
            ],
            storage_flows=[
                "browser -> signed OSS PUT (application server bytes: 0)",
                "provider URL -> Aliyun FC -> OSS (application server bytes: 0)",
                "browser <- 307 redirect <- backend authorization <- OSS",
            ],
        )

    @classmethod
    def roundtrip(
        cls, request: IntegrationRoundtripRequest
    ) -> IntegrationRoundtripResponse:
        cls._ensure_enabled()
        trace_id = f"canvas-{uuid4().hex}"
        suffix = Path(request.filename).suffix.lower() or ".bin"
        upload_object_key = f"canvas/mock/{trace_id}{suffix}"
        aiend_task = canvas_ai_execution_service.submit(
            idempotency_key=trace_id,
            payload={
                "model_code": "mock-text-v1",
                "task_type": "text_to_text",
                "prompt": request.prompt.strip(),
                "params": {"canvas_context": {"trace_id": trace_id}},
                "input_files": [],
            },
        )
        aiend_output = aiend_task["outputs"][0]
        aiend_metadata = aiend_output.get("metadata", {})
        aiend = {
            "task_id": aiend_task["task_id"],
            "model": aiend_metadata.get("model"),
            "provider": aiend_metadata.get("provider"),
            "mode": aiend_metadata.get("execution_mode"),
            "execution_owner": aiend_metadata.get("execution_owner"),
            "output_text": aiend_output.get("content"),
        }
        upload_session = storage_function_client.invoke(
            "issue_upload",
            {
                "request_id": trace_id,
                "filename": request.filename,
                "content_type": request.content_type,
                "content_length": request.content_length,
                "object_key": upload_object_key,
            },
        )
        upload_confirmation = storage_function_client.invoke(
            "verify_upload",
            {
                "object_key": upload_object_key,
                "content_length": request.content_length,
            },
        )
        provider_transfer = storage_function_client.invoke(
            "transfer_remote",
            {
                "request_id": trace_id,
                "source_url": "https://provider.example/mock-output.png",
                "object_key": f"canvas/mock/{trace_id}-generated.png",
                "content_type": "image/png",
            },
        )
        return IntegrationRoundtripResponse(
            trace_id=trace_id,
            aiend=aiend,
            upload_session=upload_session,
            upload_confirmation=upload_confirmation,
            provider_transfer=provider_transfer,
        )


integration_service = IntegrationService()
