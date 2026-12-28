from __future__ import annotations

import time
from typing import Any, ClassVar
from urllib.parse import quote

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.provider.keling.kl_client import kl_client
from applications.hidata_aiend.src.provider.keling.kl_image.kl_image_3_0 import (
    KlImage30,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
    ProviderJobResponse,
)
from applications.hidata_aiend.src.utils.exception import BusinessException


class KlImage:
    """可灵 AI 图片生成 Provider。"""

    CREATE_PATH = "/v1/images/generations"
    SUCCESS_STATUS = "succeed"
    FAILED_STATUSES: ClassVar[set[str]] = {"failed", "cancelled", "canceled"}
    MODEL_HANDLERS: ClassVar[dict[str, type[KlImage30]]] = {
        KlImage30.model_code: KlImage30,
    }

    @classmethod
    def _build_request_params(
        cls,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        handler = cls.MODEL_HANDLERS.get(context.model_code.strip().lower())
        if handler is None:
            raise BusinessException(
                f"可灵图片模型尚未注册：{context.model_code}",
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
    def _task_data(payload: dict[str, Any]) -> dict[str, Any]:
        data = payload.get("data")
        if not isinstance(data, dict):
            raise BusinessException("可灵AI返回了无效图片任务响应", 502)
        return data

    @staticmethod
    def _timestamp_seconds(value: Any) -> int:
        try:
            timestamp = int(value or 0)
        except (TypeError, ValueError):
            return 0
        return timestamp // 1000 if timestamp >= 1_000_000_000_000 else timestamp

    def submit_job(
        self,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> ProviderJobResponse:
        payload = kl_client.request(
            "POST",
            self.CREATE_PATH,
            json=self._build_request_params(request, context),
        )
        data = self._task_data(payload)
        provider_task_id = str(data.get("task_id") or "").strip()
        if not provider_task_id:
            raise BusinessException("可灵AI未返回图片任务ID", 502)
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
            f"{self.CREATE_PATH}/{quote(provider_task_id, safe='')}",
        )
        data = self._task_data(payload)
        returned_id = str(data.get("task_id") or "").strip()
        if returned_id != provider_task_id:
            raise BusinessException("可灵AI返回了不匹配的图片任务", 502)

        status = str(data.get("task_status") or "").strip().lower()
        if status in self.FAILED_STATUSES:
            from applications.hidata_aiend.src.utils.provider_terminal import terminal_provider_error
            message = str(data.get("task_status_msg") or "").strip()
            raise BusinessException(
                f"可灵AI图片生成失败：{message}" if message else "可灵AI图片生成失败",
                422, provider_error=terminal_provider_error(provider_task_id=provider_task_id, provider_status=status),
            )
        if status != self.SUCCESS_STATUS:
            if status not in {"submitted", "processing"}:
                raise BusinessException("可灵AI返回了未知图片任务状态", 502)
            return ProviderJobResponse(
                state="processing",
                provider_task_id=provider_task_id,
                poll_after_seconds=5,
                provider_state=provider_state,
            )

        task_result = data.get("task_result")
        task_result = task_result if isinstance(task_result, dict) else {}
        raw_images = task_result.get("images")
        if not isinstance(raw_images, list):
            raise BusinessException("可灵图片任务成功但未返回图片结果", 424)

        images: list[dict[str, Any]] = []
        for item in raw_images:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            if not url:
                continue
            image: dict[str, Any] = {"url": url}
            for field_name in ("index", "watermark_url"):
                value = item.get(field_name)
                if value is not None:
                    image[field_name] = value
            images.append(image)
        if not images:
            raise BusinessException("可灵图片任务成功但未返回图片地址", 424)

        result = ImageGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=str(
                payload.get("request_id") or provider_state.get("request_id") or ""
            ).strip()
            or None,
            provider_task_id=provider_task_id,
            model=context.model_id,
            created=self._timestamp_seconds(data.get("created_at")),
            images=images,
            provider_metadata={
                "model_code": context.model_code,
                "task_status": status,
                "updated_at": data.get("updated_at"),
                "final_unit_deduction": data.get("final_unit_deduction"),
                "final_balance_deduction": data.get("final_balance_deduction"),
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
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> ImageGenerateResponse:
        submitted = self.submit_job(request, context)
        provider_task_id = submitted.provider_task_id
        if not provider_task_id:
            raise BusinessException("可灵AI未返回图片任务ID", 502)

        deadline = time.monotonic() + self._poll_timeout()
        provider_state = submitted.provider_state
        while time.monotonic() < deadline:
            polled = self.poll_job(provider_task_id, provider_state, context)
            if polled.state == "completed" and polled.result is not None:
                return ImageGenerateResponse.model_validate(polled.result)
            provider_state = polled.provider_state
            time.sleep(polled.poll_after_seconds or 5)
        raise BusinessException("等待可灵AI图片生成超时", 504)


kl_image = KlImage()
