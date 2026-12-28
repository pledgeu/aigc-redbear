from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class KlVideo30:
    """可灵 3.0 Turbo 文生视频和首帧生视频请求构造器。"""

    model_code = "kling-3-0"
    TEXT_TO_VIDEO_PATH = "/text-to-video/kling-3.0-turbo"
    IMAGE_TO_VIDEO_PATH = "/image-to-video/kling-3.0-turbo"
    SUPPORTED_RESOLUTIONS = {"720p", "1080p"}
    SUPPORTED_RATIOS = {"16:9", "9:16", "1:1"}
    PROVIDER_OPTION_KEYS = {"callback_url", "external_task_id"}

    @classmethod
    def _get_provider_options(
        cls,
        request: VideoGenerateRequest,
    ) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            raise BusinessException(
                "Kling 3.0 Turbo不支持以下Provider参数："
                + ", ".join(sorted(unsupported)),
                400,
            )

        callback_url = options.get("callback_url")
        if callback_url is not None:
            parsed_url = (
                urlparse(callback_url) if isinstance(callback_url, str) else None
            )
            if (
                parsed_url is None
                or parsed_url.scheme not in {"http", "https"}
                or not parsed_url.netloc
            ):
                raise BusinessException(
                    "callback_url必须是有效的HTTP或HTTPS地址",
                    400,
                )
            options["callback_url"] = callback_url.strip()

        external_task_id = options.get("external_task_id")
        if external_task_id is not None:
            if (
                not isinstance(external_task_id, str)
                or not external_task_id.strip()
                or len(external_task_id.strip()) > 200
            ):
                raise BusinessException(
                    "external_task_id必须是长度不超过200的非空字符串",
                    400,
                )
            options["external_task_id"] = external_task_id.strip()

        return options

    @staticmethod
    def _build_prompt(request: VideoGenerateRequest) -> str:
        prompt_parts = [request.prompt]
        if request.negative_prompt:
            prompt_parts.append(f"需要避免的内容：{request.negative_prompt}")
        return "\n".join(prompt_parts)

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> tuple[str, dict[str, Any]]:
        provider_options = cls._get_provider_options(request)
        if request.videos or request.audios:
            raise BusinessException("Kling 3.0暂不接受视频或音频输入", 400)
        if len(request.images) > 1:
            raise BusinessException("Kling 3.0 Turbo最多接受一张首帧图片", 400)
        if request.images and request.images[0].role == "last_frame":
            raise BusinessException("Kling 3.0 Turbo图生视频只支持首帧图片", 400)
        if request.seed is not None or request.guidance_scale is not None:
            raise BusinessException("Kling 3.0不支持seed或guidance_scale", 400)
        if request.fps is not None:
            raise BusinessException("Kling 3.0不支持fps参数", 400)
        if request.generate_audio is not None:
            raise BusinessException("Kling 3.0 Turbo API不支持generate_audio参数", 400)
        if request.return_last_frame is not None:
            raise BusinessException("Kling 3.0不支持return_last_frame参数", 400)

        resolution = (request.resolution or "720p").lower()
        if resolution not in cls.SUPPORTED_RESOLUTIONS:
            raise BusinessException(f"Kling 3.0不支持分辨率{resolution}", 400)
        duration = request.duration or 5
        if not 3 <= duration <= 15:
            raise BusinessException("Kling 3.0视频时长必须为3到15秒", 400)

        prompt = cls._build_prompt(request)
        max_prompt_length = 2500 if request.images else 3072
        if len(prompt) > max_prompt_length:
            raise BusinessException(
                f"Kling 3.0 Turbo提示词不能超过{max_prompt_length}个字符",
                400,
            )

        settings_payload: dict[str, Any] = {
            "resolution": resolution,
            "duration": duration,
        }
        options = {"watermark_info": {"enabled": bool(request.watermark)}}
        options.update(provider_options)

        if not request.images:
            ratio = request.ratio or "16:9"
            if ratio not in cls.SUPPORTED_RATIOS:
                raise BusinessException(f"Kling 3.0不支持比例{ratio}", 400)
            settings_payload["aspect_ratio"] = ratio
            return cls.TEXT_TO_VIDEO_PATH, {
                "prompt": prompt,
                "settings": settings_payload,
                "options": options,
            }

        if request.ratio is not None:
            raise BusinessException("Kling 3.0 Turbo首帧生视频不能设置ratio", 400)

        contents: list[dict[str, Any]] = [{"type": "prompt", "text": prompt}]
        contents.append({"type": "first_frame", "url": request.images[0].url})
        return cls.IMAGE_TO_VIDEO_PATH, {
            "contents": contents,
            "settings": settings_payload,
            "options": options,
        }
