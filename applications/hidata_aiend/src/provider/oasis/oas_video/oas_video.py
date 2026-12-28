from __future__ import annotations

import time
from typing import Any, ClassVar
from urllib.parse import urlsplit, urlunsplit

import httpx

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.oasis.oas_client import oas_client
from applications.hidata_aiend.src.provider.oasis.oas_video.oas_seedance_2_0 import (
    OasSeedance20,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderJobResponse
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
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


class OasVideo:
    """OasisAPI video entry, responsible for routing and task transport."""

    UNIVERSAL_CREATE_PATH = "/v1/video/generations"
    NATIVE_CONTENT_CREATE_PATH = "/api/v3/contents/generations/tasks"
    CREATE_PATH = UNIVERSAL_CREATE_PATH
    TRANSPORT_STATE_KEY = "oasis_transport"
    NATIVE_CONTENT_TRANSPORT = "native_content"
    UNIVERSAL_TRANSPORT = "universal"
    # AIEND's caller waits 75 seconds for a staged submit.  Leave enough time
    # for AIEND to return an Oasis-specific error instead of letting the outer
    # request time out first and lose the real failure boundary.
    SUBMIT_TIMEOUT = httpx.Timeout(60.0, connect=15.0)
    SUCCESS_STATUSES: ClassVar[set[str]] = {
        "completed",
        "succeeded",
        "success",
    }
    FAILED_STATUSES: ClassVar[set[str]] = {
        "failed",
        "failure",
        "fail",
        "error",
        "cancelled",
        "canceled",
        "expired",
    }
    MODEL_HANDLERS: ClassVar[dict[str, type[OasSeedance20]]] = {
        OasSeedance20.model_code: OasSeedance20
    }
    HTTPS_UPGRADE_HOSTS: ClassVar[set[str]] = {
        "api-token.airaphone.com",
    }

    @staticmethod
    def _unwrap_task_payload(
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Accept both Oasis' wrapped and legacy flat task responses."""
        data = payload.get("data")
        return data if isinstance(data, dict) else payload

    @classmethod
    def _normalize_video_url(cls, url: str) -> str:
        """Upgrade Oasis' known content endpoint before secure persistence."""
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").strip().lower().rstrip(".")
        if parsed.scheme.lower() == "http" and hostname in cls.HTTPS_UPGRADE_HOSTS:
            return urlunsplit(
                ("https", parsed.netloc, parsed.path, parsed.query, parsed.fragment)
            )
        return url

    @classmethod
    def _build_request_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
        *,
        transport: str = UNIVERSAL_TRANSPORT,
    ) -> dict[str, Any]:
        handler = cls.MODEL_HANDLERS.get(context.model_code.strip().lower())
        if handler is None:
            raise BusinessException(f"Oasis视频模型尚未注册：{context.model_code}", 500)
        if transport == cls.NATIVE_CONTENT_TRANSPORT:
            return handler.build_native_params(request, context)
        return handler.build_params(request, context)

    @staticmethod
    def _requires_native_content(request: VideoGenerateRequest) -> bool:
        """Use the official content protocol when generic fields lose roles.

        ``asset://`` is a provider-side asset identifier rather than an HTTP
        image URL. It must always use the native ``content[]`` representation,
        including the common single-portrait case. Video, audio and
        first/last-frame controls need the same transport so their roles are
        not silently discarded by the provider-neutral endpoint.
        """
        return bool(
            len(request.images) > 1
            or request.videos
            or request.audios
            or any(
                image.url.startswith("asset://")
                for image in request.images
            )
            or any(
                image.role != "reference_image"
                for image in request.images
            )
        )

    @classmethod
    def _transport_path(cls, transport: str) -> str:
        if transport == cls.NATIVE_CONTENT_TRANSPORT:
            return cls.NATIVE_CONTENT_CREATE_PATH
        return cls.UNIVERSAL_CREATE_PATH

    def submit_job(
        self,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> ProviderJobResponse:
        transport = (
            self.NATIVE_CONTENT_TRANSPORT
            if self._requires_native_content(request)
            else self.UNIVERSAL_TRANSPORT
        )
        try:
            payload = self._unwrap_task_payload(oas_client.request(
                "POST",
                self._transport_path(transport),
                json=self._build_request_params(
                    request,
                    context,
                    transport=transport,
                ),
                timeout=self.SUBMIT_TIMEOUT,
            ))
        except BusinessException as exc:
            if exc.status_code == 504:
                # A POST read timeout is ambiguous: Oasis may already have
                # accepted and charged the task.  Surface it before Backend's
                # 75-second timeout and never auto-submit a duplicate.
                raise BusinessException(
                    "Oasis任务提交响应超时，已停止自动重复提交",
                    424,
                ) from exc
            raise
        task_id = str(payload.get("id") or payload.get("task_id") or "").strip()
        if not task_id:
            raise BusinessException("OasisAPI未返回视频任务ID", 502)
        return ProviderJobResponse(
            state="submitted",
            provider_task_id=task_id,
            poll_after_seconds=5,
            provider_state={
                self.TRANSPORT_STATE_KEY: transport,
            },
        )

    def poll_job(
        self,
        provider_task_id: str,
        provider_state: dict[str, Any],
        context: ProviderContext,
    ) -> ProviderJobResponse:
        transport = str(
            provider_state.get(self.TRANSPORT_STATE_KEY)
            or self.NATIVE_CONTENT_TRANSPORT
        )
        task = self._unwrap_task_payload(oas_client.request(
            "GET",
            f"{self._transport_path(transport)}/{provider_task_id}",
        ))
        # Legacy responses may omit the ID. An explicit mismatch cannot
        # establish either success or failure of our paid task.
        returned_id = str(task.get("id") or task.get("task_id") or "").strip()
        if returned_id and returned_id != provider_task_id:
            raise BusinessException("Oasis返回的任务ID不匹配，保留原任务继续查询", 502)
        status = str(task.get("status") or "").strip().lower()
        if status in self.FAILED_STATUSES:
            code, message, request_id = provider_failure_fields(task)
            raise BusinessException(
                f"Oasis视频生成失败：{message}" if message else "Oasis视频生成失败",
                422,
                provider_error=terminal_provider_error(
                    provider_task_id=returned_id,
                    provider_status=status,
                    provider_error_code=code,
                    provider_error_message=message,
                    provider_request_id=request_id,
                ),
            )
        if status not in self.SUCCESS_STATUSES:
            next_provider_state = {
                **provider_state,
                "provider_status": status or "unknown",
                "provider_progress": task.get("progress"),
                "provider_updated_at": task.get("updated_at"),
            }
            return ProviderJobResponse(
                state="processing",
                provider_task_id=provider_task_id,
                poll_after_seconds=5,
                provider_state=next_provider_state,
            )

        # The documented universal response returns `url` at the top level.
        # Keep the legacy fallbacks so already submitted pre-migration tasks
        # can still be collected after a rolling deployment.
        content = task.get("content")
        content = content if isinstance(content, dict) else {}
        metadata = task.get("metadata")
        metadata = metadata if isinstance(metadata, dict) else {}
        video_url = str(
            task.get("url")
            or task.get("video_url")
            or task.get("result_url")
            or metadata.get("url")
            or metadata.get("video_url")
            or content.get("url")
            or content.get("video_url")
            or content.get("file_url")
            or ""
        ).strip()
        if not video_url:
            raise terminal_provider_result_exception(
                provider_task_id=returned_id,
                provider_status=status,
                message="Oasis任务成功但未返回视频地址",
            )
        video_url = self._normalize_video_url(video_url)
        video: dict[str, Any] = {"url": video_url}
        file_url = str(content.get("file_url") or "").strip()
        if file_url and file_url != video_url:
            video["file_url"] = self._normalize_video_url(file_url)
        last_frame_url = str(content.get("last_frame_url") or "").strip()
        if last_frame_url:
            video["last_frame_url"] = self._normalize_video_url(last_frame_url)
        result = VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_task_id=provider_task_id,
            provider_request_id=task.get("request_id"),
            model=str(task.get("model") or context.model_id),
            created=self._normalize_timestamp(task.get("created_at")),
            videos=[video],
            usage=task.get("usage") if isinstance(task.get("usage"), dict) else None,
            provider_metadata={
                "model_code": context.model_code,
                "task_status": status,
                "updated_at": task.get("updated_at"),
                "transport": transport,
                "format": task.get("format"),
                "metadata": metadata or None,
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
        self,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> VideoGenerateResponse:
        submitted = self.submit_job(request, context)
        if not submitted.provider_task_id:
            raise BusinessException("OasisAPI未返回视频任务ID", 502)
        try:
            timeout = int(settings.OASIS_POLL_TIMEOUT_SECONDS or "1800")
        except ValueError as exc:
            raise RuntimeError("OASIS_POLL_TIMEOUT_SECONDS必须是整数") from exc
        if timeout <= 0:
            raise RuntimeError("OASIS_POLL_TIMEOUT_SECONDS必须大于0")
        deadline = time.monotonic() + timeout
        provider_state: dict[str, Any] = dict(submitted.provider_state)
        while time.monotonic() < deadline:
            polled = self.poll_job(
                submitted.provider_task_id,
                provider_state,
                context,
            )
            if polled.state == "completed" and polled.result is not None:
                return VideoGenerateResponse.model_validate(polled.result)
            provider_state = polled.provider_state
            time.sleep(polled.poll_after_seconds)
        raise BusinessException("等待Oasis视频生成超时", 504)


oas_video = OasVideo()
