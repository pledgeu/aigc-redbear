from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class MxH3:
    """Build MiniMax H3 Video Generation V2 requests."""

    model_code = "minimax-h3"
    SUPPORTED_RATIOS = {
        "21:9",
        "16:9",
        "4:3",
        "1:1",
        "3:4",
        "9:16",
    }
    SUPPORTED_RESOLUTIONS = {
        "768p": "768P",
        "2k": "2K",
    }
    SUPPORTED_PROVIDER_OPTIONS = {"callback_url"}

    @classmethod
    def _validate_common_params(
        cls,
        request: VideoGenerateRequest,
    ) -> tuple[int, str]:
        if len(request.prompt) > 7000:
            raise BusinessException(
                "MiniMax H3 prompt supports at most 7000 characters",
                400,
            )
        if (
            request.negative_prompt
            or request.fps is not None
            or request.seed is not None
            or request.guidance_scale is not None
            or request.generate_audio is not None
            or request.return_last_frame is not None
        ):
            raise BusinessException(
                "MiniMax H3 does not support the supplied extended parameters",
                400,
            )

        resolution = (request.resolution or "2k").lower()
        provider_resolution = cls.SUPPORTED_RESOLUTIONS.get(resolution)
        if provider_resolution is None:
            raise BusinessException(
                "MiniMax H3 resolution must be 768P or 2K",
                400,
            )

        duration = request.duration or 5
        if not 4 <= duration <= 15:
            raise BusinessException(
                "MiniMax H3 duration must be between 4 and 15 seconds",
                400,
            )
        return duration, provider_resolution

    @classmethod
    def _build_provider_options(
        cls,
        request: VideoGenerateRequest,
    ) -> dict[str, Any]:
        unsupported_options = set(request.provider_options).difference(
            cls.SUPPORTED_PROVIDER_OPTIONS
        )
        if unsupported_options:
            names = ", ".join(sorted(unsupported_options))
            raise BusinessException(
                f"MiniMax H3 does not support provider options: {names}",
                400,
            )

        callback_url = request.provider_options.get("callback_url")
        if callback_url is None:
            return {}
        if not isinstance(callback_url, str):
            raise BusinessException("MiniMax callback_url must be a string", 400)

        callback_url = callback_url.strip()
        parsed_url = urlparse(callback_url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            raise BusinessException(
                "MiniMax callback_url must be a valid HTTP or HTTPS URL",
                400,
            )
        return {"callback_url": callback_url}

    @classmethod
    def _build_content_and_ratio(
        cls,
        request: VideoGenerateRequest,
    ) -> tuple[list[dict[str, Any]], str]:
        frame_images = [
            image
            for image in request.images
            if image.role in {"first_frame", "last_frame"}
        ]
        reference_images = [
            image for image in request.images if image.role == "reference_image"
        ]
        first_frame_count = sum(image.role == "first_frame" for image in frame_images)
        last_frame_count = sum(image.role == "last_frame" for image in frame_images)

        if first_frame_count > 1 or last_frame_count > 1:
            raise BusinessException(
                "MiniMax H3 accepts at most one first frame and one last frame",
                400,
            )
        if len(reference_images) > 9:
            raise BusinessException(
                "MiniMax H3 accepts at most nine reference images",
                400,
            )
        if len(request.videos) > 3:
            raise BusinessException(
                "MiniMax H3 accepts at most three reference videos",
                400,
            )
        if len(request.audios) > 3:
            raise BusinessException(
                "MiniMax H3 accepts at most three reference audios",
                400,
            )
        if len(reference_images) + len(request.videos) + len(request.audios) > 15:
            raise BusinessException(
                "MiniMax H3 accepts at most fifteen reference assets",
                400,
            )

        has_reference_materials = bool(
            reference_images or request.videos or request.audios
        )
        if frame_images and has_reference_materials:
            raise BusinessException(
                "MiniMax H3 frame mode cannot be mixed with reference mode",
                400,
            )

        content: list[dict[str, Any]] = [{"type": "text", "text": request.prompt}]
        for image in frame_images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": image.url},
                    "role": image.role,
                }
            )
        for image in reference_images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": image.url},
                    "role": "reference_image",
                }
            )
        for video_url in request.videos:
            content.append(
                {
                    "type": "video_url",
                    "video_url": {"url": video_url},
                    "role": "reference_video",
                }
            )
        for audio_url in request.audios:
            content.append(
                {
                    "type": "audio_url",
                    "audio_url": {"url": audio_url},
                    "role": "reference_audio",
                }
            )

        if frame_images:
            return content, "adaptive"

        if has_reference_materials:
            ratio = request.ratio or "adaptive"
            if ratio != "adaptive" and ratio not in cls.SUPPORTED_RATIOS:
                raise BusinessException(
                    f"MiniMax H3 does not support ratio {ratio}",
                    400,
                )
            return content, ratio

        ratio = request.ratio or "16:9"
        if ratio not in cls.SUPPORTED_RATIOS:
            raise BusinessException(
                f"MiniMax H3 does not support ratio {ratio}",
                400,
            )
        return content, ratio

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        duration, resolution = cls._validate_common_params(request)
        content, ratio = cls._build_content_and_ratio(request)
        payload: dict[str, Any] = {
            "model": context.model_id,
            "content": content,
            "resolution": resolution,
            "duration": duration,
            "ratio": ratio,
        }
        if request.watermark is not None:
            payload["aigc_watermark"] = request.watermark
        payload.update(cls._build_provider_options(request))
        return payload
