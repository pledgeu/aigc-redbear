from __future__ import annotations

import time
from typing import Any, ClassVar

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.keling.kl_client import kl_client
from applications.hidata_aiend.src.provider.keling.kl_video.kl_video_3_0 import (
    KlVideo30,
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


from applications.hidata_aiend.src.provider.keling.kl_video.kl_video_4_0 import KlVideo40


class KlVideo:
    """可灵 AI 3.0 Turbo 视频生成 Provider。"""

    QUERY_PATH = "/tasks"
    SUCCESS_STATUS = "succeeded"
    FAILED_STATUSES: ClassVar[set[str]] = {"failed", "cancelled", "canceled"}
    MODEL_HANDLERS: ClassVar[dict[str, type[KlVideo30]]] = {
        KlVideo30.model_code: KlVideo30,
        KlVideo40.model_code: KlVideo40,
    }

    @classmethod
    def _build_request(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> tuple[str, dict[str, Any]]:
        handler = cls.MODEL_HANDLERS.get(context.model_code.strip().lower())
        if handler is None:
            raise BusinessException(
                f"可灵视频模型尚未注册：{context.model_code}",
                500,
            )
        return handler.build_params(request, context)

    @staticmethod
    def _poll_timeout() -> int:
        try:
            timeout = int(settings.KELING_POLL_TIMEOUT_SECONDS or "1800")
        except ValueError as exc:
            raise RuntimeError("KELING_POLL_TIMEOUT_SECONDS必须是整数") from exc
        if timeout <= 0:
            raise RuntimeError("KELING_POLL_TIMEOUT_SECONDS必须大于0")
        return timeout

    @staticmethod
    def _timestamp_seconds(value: Any) -> int:
        try:
            timestamp = int(value or 0)
        except (TypeError, ValueError):
            return 0
        return timestamp // 1000 if timestamp >= 1_000_000_000_000 else timestamp

    @staticmethod
    def _create_data(payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data")
        if not isinstance(data, dict):
            raise BusinessException("可灵AI返回了无效视频任务响应", 502)
        return data

    @staticmethod
    def _query_task(
        payload: dict[str, Any],
        provider_task_id: str,
    ) -> dict[str, Any]:
        data = payload.get("data")
        if not isinstance(data, list) or not data:
            raise BusinessException("可灵AI返回了无效视频任务查询结果", 502)
        matches = [
            item
            for item in data
            if isinstance(item, dict)
            and str(item.get("id") or "").strip() == provider_task_id
        ]
        if len(matches) != 1:
            raise BusinessException("可灵AI返回了不匹配的视频任务", 502)
        return matches[0]

    def submit_job(
        self,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> ProviderJobResponse:
        path, params = self._build_request(request, context)
        payload = kl_client.request("POST", path, json=params)
        data = self._create_data(payload)
        provider_task_id = str(data.get("id") or "").strip()
        if not provider_task_id:
            raise BusinessException("可灵AI未返回视频任务ID", 502)
        return ProviderJobResponse(
            state="submitted",
            provider_task_id=provider_task_id,
            poll_after_seconds=5,
            provider_state={"request_id": payload.get("request_id")},
        )

    def poll_job(
        self,
        provider_task_id: str,
        provider_state: dict[str, Any],
        context: ProviderContext,
    ) -> ProviderJobResponse:
        payload = kl_client.request(
            "GET",
            self.QUERY_PATH,
            params={"task_ids": provider_task_id},
        )
        task = self._query_task(payload, provider_task_id)
        status = str(task.get("status") or "").strip().lower()
        if status in self.FAILED_STATUSES:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            message = str(task.get("message") or "").strip()
            raise BusinessException(
                f"可灵AI视频生成失败：{message}" if message else "可灵AI视频生成失败",
                422, provider_error=terminal_provider_error(provider_task_id=provider_task_id, provider_status=status),
            )
        if status != self.SUCCESS_STATUS:
            if status not in {"submitted", "processing"}:
                raise BusinessException("可灵AI返回了未知视频任务状态", 502)
            return ProviderJobResponse(
                state="processing",
                provider_task_id=provider_task_id,
                poll_after_seconds=5,
                provider_state=provider_state,
            )

        raw_outputs = task.get("outputs")
        if not isinstance(raw_outputs, list):
            raise BusinessException("可灵视频任务成功但未返回输出结果", 424)
        videos: list[dict[str, Any]] = []
        for item in raw_outputs:
            if not isinstance(item, dict) or item.get("type") != "video":
                continue
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            video: dict[str, Any] = {"url": url}
            for field_name in ("id", "duration", "watermark_url"):
                value = item.get(field_name)
                if value is not None:
                    video[field_name] = value
            videos.append(video)
        if not videos:
            raise BusinessException("可灵视频任务成功但未返回视频地址", 424)

        billing = task.get("billing")
        result = VideoGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=str(
                payload.get("request_id") or provider_state.get("request_id") or ""
            ).strip()
            or None,
            provider_task_id=provider_task_id,
            model=context.model_id,
            created=self._timestamp_seconds(task.get("create_time")),
            videos=videos,
            usage={"billing": billing} if isinstance(billing, list) else None,
            provider_metadata={
                "model_code": context.model_code,
                "task_status": status,
                "updated_at": task.get("update_time"),
                "external_task_id": task.get("external_id"),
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
        submitted = self.submit_job(request, context)
        provider_task_id = submitted.provider_task_id
        if not provider_task_id:
            raise BusinessException("可灵AI未返回视频任务ID", 502)

        deadline = time.monotonic() + self._poll_timeout()
        provider_state = submitted.provider_state
        while time.monotonic() < deadline:
            polled = self.poll_job(provider_task_id, provider_state, context)
            if polled.state == "completed" and polled.result is not None:
                return VideoGenerateResponse.model_validate(polled.result)
            provider_state = polled.provider_state
            time.sleep(polled.poll_after_seconds or 5)
        raise BusinessException("等待可灵AI视频生成超时", 504)


kl_video = KlVideo()
