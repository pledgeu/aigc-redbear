from __future__ import annotations

import time
from typing import Any, ClassVar

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.spacex_ai.sa_client import sa_client
from applications.hidata_aiend.src.provider.spacex_ai.sa_video.sa_grok_video import (
    SaGrokVideo,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class SaVideo:
    """xAI asynchronous video generation and editing entry."""

    MODEL_HANDLERS: ClassVar[dict[str, type[SaGrokVideo]]] = {
        SaGrokVideo.model_code: SaGrokVideo
    }
    FAILED_STATUSES = {"failed", "expired", "cancelled", "canceled"}

    @classmethod
    def _build_request_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> tuple[str, dict[str, Any]]:
        handler = cls.MODEL_HANDLERS.get(context.model_code.strip().lower())
        if handler is None:
            raise BusinessException(f"xAI视频模型尚未注册：{context.model_code}", 500)
        return handler.build_params(request, context)

    def generate(
        self, request: VideoGenerateRequest, context: ProviderContext
    ) -> VideoGenerateResponse:
        path, payload = self._build_request_params(request, context)
        submitted = sa_client.request("POST", path, json=payload)
        request_id = str(submitted.get("request_id") or "").strip()
        if not request_id:
            raise BusinessException("xAI未返回视频任务ID", 502)

        try:
            timeout = int(settings.SPACEXAI_POLL_TIMEOUT_SECONDS or "900")
        except ValueError as exc:
            raise RuntimeError("SPACEXAI_POLL_TIMEOUT_SECONDS必须是整数") from exc
        if timeout <= 0:
            raise RuntimeError("SPACEXAI_POLL_TIMEOUT_SECONDS必须大于0")

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = sa_client.request("GET", f"/videos/{request_id}")
            status = str(result.get("status") or "").strip().lower()
            if status == "done":
                return self._build_response(result, request_id, context)
            if status in self.FAILED_STATUSES:
                error = result.get("error")
                message = (
                    str(error.get("message") or "").strip()
                    if isinstance(error, dict)
                    else str(error or "").strip()
                )
                raise BusinessException(
                    f"xAI视频生成失败：{message}" if message else "xAI视频生成失败",
                    422,
                )
            if status not in {"pending", "processing", "queued"}:
                raise BusinessException(f"xAI返回了未知视频任务状态：{status}", 502)
            time.sleep(5)
        raise BusinessException("等待xAI视频生成超时", 504)

    @staticmethod
    def _build_response(
        response: dict[str, Any], request_id: str, context: ProviderContext
    ) -> VideoGenerateResponse:
        video = response.get("video")
        if not isinstance(video, dict) or not str(video.get("url") or "").strip():
            raise BusinessException("xAI任务完成但未返回视频地址", 502)
        normalized_video: dict[str, Any] = {"url": str(video["url"]).strip()}
        for field in ("duration", "respect_moderation"):
            if video.get(field) is not None:
                normalized_video[field] = video[field]
        return VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_task_id=request_id,
            model=str(response.get("model") or context.model_id).strip(),
            videos=[normalized_video],
            usage=response.get("usage")
            if isinstance(response.get("usage"), dict)
            else None,
            provider_metadata={
                "model_code": context.model_code,
                "task_status": "done",
                "progress": response.get("progress"),
            },
        )


sa_video = SaVideo()
