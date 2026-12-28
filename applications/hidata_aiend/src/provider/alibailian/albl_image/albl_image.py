from typing import Any, ClassVar
from urllib.parse import urlparse

from applications.hidata_aiend.src.provider.alibailian.albl_client import (
    albl_client,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_qwen_image_3_0 import (
    AlblQwenImage30,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_qwen_image_3_0_pro import (
    AlblQwenImage30Pro,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_vidu import (
    AlblVidu,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_vidu2_fast import (
    AlblVidu2Fast,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_vidu2_pro import (
    AlblVidu2Pro,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_vidu3_fast import (
    AlblVidu3Fast,
)
from applications.hidata_aiend.src.provider.alibailian.albl_image.albl_z_image_turbo import (
    AlblZImageTurbo,
)
from applications.hidata_aiend.src.provider.alibailian.albl_task import (
    albl_task_client,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblImage:
    """阿里百炼图片模型的统一原生HTTP调用入口。"""

    SUBMIT_PATH = "/services/aigc/image-generation/generation"
    TASK_TIMEOUT_SECONDS = 1800.0
    POLL_INTERVAL_SECONDS = 5.0
    MODEL_BUILDERS: ClassVar[dict[str, type]] = {
        builder.model_code: builder
        for builder in (
            AlblQwenImage30,
            AlblQwenImage30Pro,
            AlblZImageTurbo,
            AlblVidu,
            AlblVidu2Fast,
            AlblVidu2Pro,
            AlblVidu3Fast,
        )
    }

    @classmethod
    def _builder(cls, context: ProviderContext) -> type:
        builder = cls.MODEL_BUILDERS.get(context.model_code)
        if builder is None:
            raise BusinessException(
                f"阿里百炼图片模型尚未配置调用器：{context.model_code}",
                500,
            )
        return builder

    @staticmethod
    def _normalize_identifier(value: Any) -> str | None:
        normalized = str(value or "").strip()
        return normalized or None

    @staticmethod
    def _valid_url(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        value = value.strip()
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            return None
        return value

    @classmethod
    def _extract_images(cls, output: dict[str, Any]) -> list[dict[str, Any]]:
        images: list[dict[str, Any]] = []
        results = output.get("results")
        if isinstance(results, dict):
            results = [results]
        if isinstance(results, list):
            for result in results:
                if not isinstance(result, dict):
                    continue
                url = cls._valid_url(result.get("url") or result.get("image_url"))
                if url:
                    image = {"url": url}
                    for key in ("orig_prompt", "actual_prompt"):
                        if result.get(key) is not None:
                            image[key] = result[key]
                    images.append(image)

        choices = output.get("choices")
        if isinstance(choices, list):
            for choice in choices:
                if not isinstance(choice, dict):
                    continue
                message = choice.get("message")
                message = message if isinstance(message, dict) else {}
                content = message.get("content")
                if not isinstance(content, list):
                    continue
                for item in content:
                    if not isinstance(item, dict):
                        continue
                    url = cls._valid_url(item.get("image") or item.get("url"))
                    if url:
                        images.append({"url": url})
        return images

    @classmethod
    def _build_response(
        cls,
        payload: dict[str, Any],
        context: ProviderContext,
        task_id: str | None,
    ) -> ImageGenerateResponse:
        output = albl_task_client.output(payload)
        images = cls._extract_images(output)
        if not images:
            raise BusinessException("阿里百炼图片任务成功，但未返回有效图片地址", 502)

        usage = payload.get("usage")
        if not isinstance(usage, dict):
            usage = None
        metadata: dict[str, Any] = {
            "model_code": context.model_code,
            "model_ref": context.model_ref,
            "task_status": str(output.get("task_status") or "").strip(),
            "output_count": len(images),
        }
        for key in ("submit_time", "scheduled_time", "end_time", "task_metrics"):
            if output.get(key) is not None:
                metadata[key] = output[key]

        return ImageGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=cls._normalize_identifier(payload.get("request_id")),
            provider_task_id=cls._normalize_identifier(task_id),
            model=context.model_id,
            created=0,
            images=images,
            usage=usage,
            provider_metadata=metadata,
        )

    def generate(
        self,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> ImageGenerateResponse:
        builder = self._builder(context)
        payload = builder.build_params(request=request, context=context)
        submit_path = getattr(builder, "submit_path", self.SUBMIT_PATH)
        if getattr(builder, "async_task", True):
            result, task_id = albl_task_client.run(
                submit_path,
                payload,
                timeout=self.TASK_TIMEOUT_SECONDS,
                poll_interval=self.POLL_INTERVAL_SECONDS,
            )
        else:
            result = albl_client.request("POST", submit_path, json=payload)
            task_id = None
        return self._build_response(result, context, task_id)


albl_image = AlblImage()
