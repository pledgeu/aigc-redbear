from __future__ import annotations

from typing import Any, ClassVar
from urllib.parse import urlparse

from applications.hidata_aiend.src.provider.spacex_ai.sa_client import sa_client
from applications.hidata_aiend.src.provider.spacex_ai.sa_image.sa_grok_image import (
    SaGrokImage,
)
from applications.hidata_aiend.src.provider.spacex_ai.sa_image.sa_grok_image_quality import (
    SaGrokImageQuality,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class SaImage:
    """xAI image generation/editing entry and response normalizer."""

    MODEL_HANDLERS: ClassVar[
        dict[str, type[SaGrokImage] | type[SaGrokImageQuality]]
    ] = {
        SaGrokImage.model_code: SaGrokImage,
        SaGrokImageQuality.model_code: SaGrokImageQuality,
    }

    @classmethod
    def _build_request_params(
        cls, request: ImageGenerateRequest, context: ProviderContext
    ) -> tuple[str, dict[str, Any]]:
        handler = cls.MODEL_HANDLERS.get(context.model_code.strip().lower())
        if handler is None:
            raise BusinessException(f"xAI图片模型尚未注册：{context.model_code}", 500)
        return handler.build_params(request, context)

    @staticmethod
    def _build_response(
        response: dict[str, Any], context: ProviderContext
    ) -> ImageGenerateResponse:
        data = response.get("data")
        if not isinstance(data, list) or not data:
            raise BusinessException("xAI未返回图片结果", 502)

        images: list[dict[str, Any]] = []
        for item in data:
            if not isinstance(item, dict):
                raise BusinessException("xAI返回了无效图片结果", 502)
            url = str(item.get("url") or "").strip()
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise BusinessException("xAI返回了无效图片地址", 502)
            image: dict[str, Any] = {"url": url}
            for field in ("mime_type", "revised_prompt"):
                if item.get(field) is not None:
                    image[field] = item[field]
            images.append(image)

        created = response.get("created")
        created = (
            created
            if isinstance(created, int)
            and not isinstance(created, bool)
            and created >= 0
            else 0
        )
        request_id = str(response.get("id") or response.get("request_id") or "").strip()
        return ImageGenerateResponse(
            provider_name=context.provider_code,
            provider_request_id=request_id or None,
            model=str(response.get("model") or context.model_id).strip(),
            created=created,
            images=images,
            usage=response.get("usage")
            if isinstance(response.get("usage"), dict)
            else None,
            provider_metadata={
                "model_code": context.model_code,
                "output_count": len(images),
            },
        )

    def generate(
        self, request: ImageGenerateRequest, context: ProviderContext
    ) -> ImageGenerateResponse:
        path, payload = self._build_request_params(request, context)
        return self._build_response(
            sa_client.request("POST", path, json=payload), context
        )


sa_image = SaImage()
