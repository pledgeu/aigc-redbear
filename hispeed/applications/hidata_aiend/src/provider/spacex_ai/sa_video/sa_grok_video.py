from __future__ import annotations

from typing import Any

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class SaGrokVideo:
    """xAI Grok Imagine video request builder for all documented modes."""

    model_code = "grok-video"
    SUPPORTED_RATIOS = {"16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"}
    OPTION_KEYS = {"mode"}

    @classmethod
    def build_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> tuple[str, dict[str, Any]]:
        cls._validate_common(request)
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.OPTION_KEYS
        if unsupported:
            fields = ", ".join(sorted(unsupported))
            raise BusinessException(f"xAI视频模型不支持以下provider参数：{fields}", 400)

        if request.videos:
            return cls._build_video_input(request, context, options)
        if options.get("mode") is not None:
            raise BusinessException("xAI mode仅在提供视频输入时使用", 400)

        duration = request.duration if request.duration is not None else 5
        if not 1 <= duration <= 15:
            raise BusinessException("xAI视频时长必须为1到15秒", 400)
        resolution = (request.resolution or "480p").lower()
        if resolution not in {"480p", "720p"}:
            raise BusinessException("xAI视频仅支持480p或720p", 400)
        ratio = request.ratio or "16:9"
        if ratio not in cls.SUPPORTED_RATIOS:
            raise BusinessException(f"xAI视频模型不支持比例{ratio}", 400)

        payload: dict[str, Any] = {
            "model": context.model_id,
            "prompt": request.prompt,
            "duration": duration,
            "aspect_ratio": ratio,
            "resolution": resolution,
        }
        if request.images:
            if len(request.images) > 7:
                raise BusinessException("xAI视频最多接受七张参考图", 400)
            roles = {image.role for image in request.images}
            if "last_frame" in roles:
                raise BusinessException("xAI视频不支持last_frame图片角色", 400)
            if roles == {"first_frame"} and len(request.images) == 1:
                payload["image"] = {"url": request.images[0].url}
            elif roles == {"reference_image"}:
                if duration > 10:
                    raise BusinessException("xAI参考图生视频时长不能超过10秒", 400)
                payload["reference_images"] = [
                    {"url": image.url} for image in request.images
                ]
            else:
                raise BusinessException("xAI首帧图和参考图不能混合使用", 400)
        return "/videos/generations", payload

    @classmethod
    def _build_video_input(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
        options: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        if len(request.videos) != 1:
            raise BusinessException("xAI视频编辑或扩展仅接受一个视频输入", 400)
        if request.images:
            raise BusinessException("xAI视频输入不能与图片输入混用", 400)
        mode = str(options.get("mode") or "edit").strip().lower()
        if mode not in {"edit", "extend"}:
            raise BusinessException("xAI mode仅支持edit或extend", 400)
        if request.ratio is not None or request.resolution is not None:
            raise BusinessException("xAI视频编辑或扩展不支持ratio和resolution", 400)

        payload: dict[str, Any] = {
            "model": context.model_id,
            "prompt": request.prompt,
            "video": {"url": request.videos[0]},
        }
        if mode == "edit":
            if request.duration is not None:
                raise BusinessException("xAI视频编辑不支持duration", 400)
            return "/videos/edits", payload

        if request.duration is not None:
            if not 2 <= request.duration <= 10:
                raise BusinessException("xAI视频扩展时长必须为2到10秒", 400)
            payload["duration"] = request.duration
        return "/videos/extensions", payload

    @staticmethod
    def _validate_common(request: VideoGenerateRequest) -> None:
        if request.audios:
            raise BusinessException("xAI视频模型不支持音频输入", 400)
        unsupported = {
            "negative_prompt": request.negative_prompt is not None,
            "fps": request.fps is not None,
            "seed": request.seed is not None,
            "guidance_scale": request.guidance_scale is not None,
            "generate_audio": request.generate_audio is not None,
            "watermark": request.watermark is not None,
            "return_last_frame": request.return_last_frame is not None,
        }
        fields = [name for name, supplied in unsupported.items() if supplied]
        if fields:
            raise BusinessException(
                f"xAI视频模型不支持以下参数：{', '.join(fields)}", 400
            )
