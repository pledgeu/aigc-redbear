from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.minimax.mx_client import (
    mx_h3_client,
)
from applications.hidata_aiend.src.provider.minimax.mx_video.mx_h3 import MxH3
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class MxVideo:
    """MiniMax H3 V2 multimodal video generation provider."""

    client = mx_h3_client

    SUCCESS_STATUS = "succeeded"
    FAILED_STATUSES = {
        "failed",
        "cancelled",
        "expired",
    }
    MODEL_HANDLERS = {
        MxH3.model_code: MxH3,
    }

    @classmethod
    def _get_model_handler(cls, context: ProviderContext):
        model_code = getattr(context, "model_code", None)
        if not isinstance(model_code, str) or not model_code.strip():
            raise BusinessException("MiniMax视频请求缺少有效模型编码", 500)
        model_code = model_code.strip().lower()
        handler = cls.MODEL_HANDLERS.get(model_code)
        if handler is None:
            raise BusinessException(
                f"MiniMax视频模型尚未注册：{model_code}",
                500,
            )
        return handler

    @classmethod
    def _build_request_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        handler = cls._get_model_handler(context)
        return handler.build_params(request, context)

    @staticmethod
    def _poll_timeout() -> int:
        try:
            timeout = int(settings.MINIMAX_POLL_TIMEOUT_SECONDS or "1800")
        except ValueError as exc:
            raise RuntimeError("MINIMAX_POLL_TIMEOUT_SECONDS必须是整数") from exc
        if timeout <= 0:
            raise RuntimeError("MINIMAX_POLL_TIMEOUT_SECONDS必须大于0")
        return timeout

    @classmethod
    def _task_failure_exception(
        cls,
        task: dict[str, Any],
        status_code: int,
    ) -> BusinessException:
        error = task.get("error")
        error_code = (
            str(error.get("code") or "").strip() if isinstance(error, dict) else ""
        )
        error_message = (
            str(error.get("message") or "").strip() if isinstance(error, dict) else ""
        )
        if error_code == "1026":
            return BusinessException(
                "MiniMax拒绝了包含敏感内容的生成请求",
                400,
            )
        if error_code == "2013" and "image size" in error_message.lower():
            return BusinessException(
                "MiniMax H3参考图片尺寸不符合要求，"
                "图片宽和高必须均在256到5760像素之间。"
                "错误码：2013",
                422,
            )

        details = ""
        if error_message:
            details = "：" + " ".join(error_message.split())[:500]
        code_text = f" 错误码：{error_code}" if error_code else ""
        return BusinessException(
            f"MiniMax视频生成失败{details}{code_text}",
            status_code,
        )

    def _poll(
        self,
        provider_task_id: str,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + self._poll_timeout()

        while True:
            encoded_task_id = quote(
                provider_task_id,
                safe="",
            )
            payload = self.client.request(
                "GET",
                (f"/v2/query/video_generation/{encoded_task_id}"),
                timeout=(15, 120),
            )
            task = payload.get("task")
            if not isinstance(task, dict):
                raise BusinessException(
                    "MiniMax返回了无效任务响应",
                    502,
                )

            returned_task_id = str(task.get("id") or "").strip()
            if returned_task_id and returned_task_id != provider_task_id:
                raise BusinessException(
                    "MiniMax返回了不匹配的任务响应",
                    502,
                )

            status = str(task.get("status") or "").strip().lower()
            if status == self.SUCCESS_STATUS:
                return task
            if status == "expired":
                raise BusinessException(
                    "MiniMax视频生成任务已超时",
                    504,
                )
            if status in self.FAILED_STATUSES:
                raise self._task_failure_exception(
                    task,
                    502,
                )
            if status not in {
                "queued",
                "running",
            }:
                raise BusinessException(
                    "MiniMax返回了未知任务状态",
                    502,
                )
            if time.monotonic() >= deadline:
                raise BusinessException(
                    "等待MiniMax视频生成超时",
                    504,
                )
            time.sleep(5)

    def submit_job(
        self,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> ProviderJobResponse:
        payload = self.client.request(
            "POST",
            "/v2/video_generation",
            json=self._build_request_params(request, context),
            timeout=(15, 120),
        )
        provider_task_id = str(payload.get("task_id") or "").strip()
        if not provider_task_id:
            raise BusinessException("MiniMax未返回视频任务ID", 502)
        return ProviderJobResponse(
            state="submitted",
            provider_task_id=provider_task_id,
            poll_after_seconds=5,
            provider_state={
                "requested_duration": request.duration or 5,
                "image_count": len(request.images),
            },
        )

    def poll_job(
        self,
        provider_task_id: str,
        provider_state: dict[str, Any],
        context: ProviderContext,
    ) -> ProviderJobResponse:
        payload = self.client.request(
            "GET",
            f"/v2/query/video_generation/{quote(provider_task_id, safe='')}",
            timeout=(15, 120),
        )
        task = payload.get("task")
        if not isinstance(task, dict):
            raise BusinessException("MiniMax返回了无效任务响应", 502)
        returned_id = str(task.get("id") or "").strip()
        if returned_id != provider_task_id:
            raise BusinessException("MiniMax返回了不匹配的任务响应", 502)
        status = str(task.get("status") or "").strip().lower()
        if status in self.FAILED_STATUSES:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            error = (BusinessException("MiniMax视频生成任务已过期", 422) if status == "expired"
                     else self._task_failure_exception(task, 422))
            error.provider_error = terminal_provider_error(provider_task_id=provider_task_id, provider_status=status)
            raise error
        if status != self.SUCCESS_STATUS:
            if status not in {"queued", "running"}:
                raise BusinessException("MiniMax返回了未知任务状态", 502)
            return ProviderJobResponse(
                state="processing",
                provider_task_id=provider_task_id,
                poll_after_seconds=5,
                provider_state=provider_state,
            )
        content = task.get("content")
        video_url = (
            str(content.get("url") or "").strip() if isinstance(content, dict) else ""
        )
        if not video_url:
            raise BusinessException("MiniMax任务成功但未返回视频地址", 424)
        raw_usage = task.get("usage")
        usage_source = raw_usage if isinstance(raw_usage, dict) else {}
        raw_duration = (
            task.get("duration")
            or usage_source.get("output_seconds")
            or provider_state.get("requested_duration")
            or 5
        )
        try:
            duration = int(raw_duration)
        except (TypeError, ValueError) as exc:
            raise BusinessException("MiniMax返回了无效视频时长", 502) from exc
        if duration <= 0:
            raise BusinessException("MiniMax返回了无效视频时长", 502)
        usage = {
            "input_video_duration": usage_source.get("input_seconds", 0) or 0,
            "output_video_duration": (usage_source.get("output_seconds") or duration),
            "total_seconds": usage_source.get("total_seconds") or duration,
            "image_count": (
                usage_source.get("input_image_count")
                or provider_state.get("image_count", 0)
            ),
            "input_audio_duration": usage_source.get("input_audio_seconds", 0) or 0,
            "total_tokens": usage_source.get("total_tokens", 0) or 0,
            "prompt_tokens": usage_source.get("prompt_tokens", 0) or 0,
            "completion_tokens": usage_source.get("completion_tokens", 0) or 0,
        }
        result = VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_task_id=provider_task_id,
            model=str(task.get("model") or context.model_id).strip(),
            created=int(task.get("created_at") or 0),
            videos=[{"url": video_url, "duration": duration}],
            usage=usage,
            provider_metadata={
                "model_code": context.model_code,
                "task_status": self.SUCCESS_STATUS,
                "resolution": str(task.get("resolution") or "2K"),
                "ratio": str(task.get("ratio") or ""),
                "duration": duration,
                "task_type": task.get("task_type"),
                "modality": task.get("modality"),
                "updated_at": task.get("updated_at"),
            },
        )
        return ProviderJobResponse(
            state="completed",
            provider_task_id=provider_task_id,
            provider_state=provider_state,
            result=result.model_dump(mode="json"),
        )

    def generate(
        self,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> VideoGenerateResponse:
        payload = self.client.request(
            "POST",
            "/v2/video_generation",
            json=self._build_request_params(
                request,
                context,
            ),
            timeout=(15, 120),
        )
        provider_task_id = str(payload.get("task_id") or "").strip()
        if not provider_task_id:
            raise BusinessException(
                "MiniMax未返回视频任务ID",
                502,
            )

        task = self._poll(provider_task_id)
        content = task.get("content")
        video_url = (
            str(content.get("url") or "").strip() if isinstance(content, dict) else ""
        )
        if not video_url:
            raise BusinessException(
                "MiniMax任务成功但未返回视频地址",
                502,
            )

        raw_usage = task.get("usage")
        raw_usage = raw_usage if isinstance(raw_usage, dict) else {}
        raw_duration = (
            task.get("duration")
            or raw_usage.get("output_seconds")
            or request.duration
            or 5
        )
        if isinstance(raw_duration, bool):
            raise BusinessException(
                "MiniMax返回了无效视频时长",
                502,
            )
        try:
            duration = int(raw_duration)
        except (TypeError, ValueError) as exc:
            raise BusinessException(
                "MiniMax返回了无效视频时长",
                502,
            ) from exc
        if duration <= 0:
            raise BusinessException(
                "MiniMax返回了无效视频时长",
                502,
            )
        usage = {
            "input_video_duration": (
                raw_usage.get(
                    "input_seconds",
                    0,
                )
                or 0
            ),
            "output_video_duration": (
                raw_usage.get(
                    "output_seconds",
                )
                or duration
            ),
            "total_seconds": raw_usage.get(
                "total_seconds",
            )
            or duration,
            "image_count": raw_usage.get(
                "input_image_count",
            )
            or len(request.images),
            "input_audio_duration": raw_usage.get("input_audio_seconds", 0) or 0,
            "total_tokens": raw_usage.get("total_tokens", 0) or 0,
            "prompt_tokens": raw_usage.get("prompt_tokens", 0) or 0,
            "completion_tokens": raw_usage.get("completion_tokens", 0) or 0,
        }
        ratio = str(task.get("ratio") or "").strip()
        resolution = str(task.get("resolution") or "2K").strip()

        return VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_task_id=provider_task_id,
            model=(str(task.get("model") or context.model_id).strip()),
            created=int(task.get("created_at") or 0),
            videos=[
                {
                    "url": video_url,
                    "duration": duration,
                }
            ],
            usage=usage,
            provider_metadata={
                "model_code": (context.model_code),
                "task_status": (self.SUCCESS_STATUS),
                "resolution": resolution,
                "ratio": ratio,
                "duration": duration,
                "task_type": task.get("task_type"),
                "modality": task.get("modality"),
                "updated_at": task.get("updated_at"),
            },
        )


mx_video = MxVideo()
