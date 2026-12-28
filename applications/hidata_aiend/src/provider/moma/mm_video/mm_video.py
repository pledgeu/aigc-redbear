from __future__ import annotations

import time
from typing import Any, ClassVar

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.moma.mm_client import mm_client
from applications.hidata_aiend.src.provider.moma.mm_video.mm_seedance_2_0 import (
    MmSeedance20,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import (
    provider_failure_fields,
    terminal_provider_error,
    terminal_provider_result_exception,
)


class MmVideo:
    """移动云 MoMA 视频任务提交、查询与统一响应转换。"""

    CREATE_PATH = "/api/v3/contents/generations/tasks"
    SUCCESS_STATUS = "succeeded"
    FAILED_STATUSES: ClassVar[set[str]] = {
        "failed",
        "cancelled",
        "canceled",
        "expired",
    }
    MODEL_HANDLERS: ClassVar[dict[str, type[MmSeedance20]]] = {
        MmSeedance20.model_code: MmSeedance20
    }

    @classmethod
    def _build_request_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        handler = cls.MODEL_HANDLERS.get(context.model_code.strip().lower())
        if handler is None:
            raise BusinessException(
                f"移动云MoMA视频模型尚未注册：{context.model_code}", 500
            )
        return handler.build_params(request, context)

    def submit_job(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> ProviderJobResponse:
        payload = mm_client.request(
            "POST",
            self.CREATE_PATH,
            json=self._build_request_params(request, context),
        )
        provider_task_id = str(
            payload.get("id") or payload.get("task_id") or ""
        ).strip()
        if not provider_task_id:
            raise BusinessException("移动云MoMA未返回视频任务ID", 502)
        return ProviderJobResponse(
            state="submitted",
            provider_task_id=provider_task_id,
            poll_after_seconds=5,
        )

    def poll_job(
        self,
        provider_task_id: str,
        provider_state: dict[str, Any],
        context: ProviderContext,
    ) -> ProviderJobResponse:
        task = mm_client.request("GET", f"{self.CREATE_PATH}/{provider_task_id}")
        returned_id = str(task.get("id") or task.get("task_id") or "").strip()
        if returned_id and returned_id != provider_task_id:
            raise BusinessException("移动云MoMA返回的任务ID不匹配，保留原任务继续查询", 502)
        status = str(task.get("status") or "").strip().lower()
        if status in self.FAILED_STATUSES:
            error = task.get("error")
            error = error if isinstance(error, dict) else {}
            message = str(error.get("message") or "").strip()
            detail = f"：{message}" if message else ""
            code, reason, request_id = provider_failure_fields(task)
            raise BusinessException(
                f"移动云MoMA视频生成失败{detail}", 422,
                provider_error=terminal_provider_error(
                    provider_task_id=returned_id,
                    provider_status=status,
                    provider_error_code=code,
                    provider_error_message=reason,
                    provider_request_id=request_id,
                ),
            )
        if status != self.SUCCESS_STATUS:
            return ProviderJobResponse(
                state="processing",
                provider_task_id=provider_task_id,
                poll_after_seconds=5,
                provider_state=provider_state,
            )

        content = task.get("content")
        content = content if isinstance(content, dict) else {}
        video_url = str(
            content.get("video_url") or content.get("file_url") or ""
        ).strip()
        if not video_url:
            raise terminal_provider_result_exception(
                provider_task_id=returned_id,
                provider_status=status,
                message="移动云MoMA任务成功但未返回视频地址",
            )

        video: dict[str, Any] = {"url": video_url}
        file_url = str(content.get("file_url") or "").strip()
        if file_url and file_url != video_url:
            video["file_url"] = file_url
        last_frame_url = str(content.get("last_frame_url") or "").strip()
        if last_frame_url:
            video["last_frame_url"] = last_frame_url

        provider_request_id = str(
            task.get("request_id") or task.get("_request_id") or ""
        ).strip()
        result = VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=provider_request_id or None,
            provider_task_id=provider_task_id,
            model=str(task.get("model") or context.model_id),
            created=self._normalize_timestamp(task.get("created_at")),
            videos=[video],
            usage=task.get("usage") if isinstance(task.get("usage"), dict) else None,
            provider_metadata={
                "model_code": context.model_code,
                "task_status": status,
            },
        )
        return ProviderJobResponse(
            state="completed",
            provider_task_id=provider_task_id,
            result=result.model_dump(mode="json"),
        )

    @staticmethod
    def _normalize_timestamp(value: Any) -> int:
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
            return value
        if isinstance(value, float) and value >= 0:
            return int(value)
        return 0

    def generate(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> VideoGenerateResponse:
        submitted = self.submit_job(request, context)
        try:
            timeout = int(settings.MOMA_POLL_TIMEOUT_SECONDS or "1800")
        except ValueError as exc:
            raise RuntimeError("MOMA_POLL_TIMEOUT_SECONDS必须是整数") from exc
        if timeout <= 0:
            raise RuntimeError("MOMA_POLL_TIMEOUT_SECONDS必须大于0")

        deadline = time.monotonic() + timeout
        provider_state: dict[str, Any] = {}
        while time.monotonic() < deadline:
            polled = self.poll_job(
                submitted.provider_task_id,
                provider_state,
                context,
            )
            if polled.state == "completed" and polled.result is not None:
                return VideoGenerateResponse.model_validate(polled.result)
            provider_state = polled.provider_state
            time.sleep(polled.poll_after_seconds or 5)
        raise BusinessException("等待移动云MoMA视频生成超时", 504)


mm_video = MmVideo()
