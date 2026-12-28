from typing import Any
from urllib.parse import urlparse

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class MmSeedance20:
    """移动云 MoMA Seedance 2.0 参数适配器。"""

    model_code = "moma-seedance-2-0"
    SUPPORTED_RATIOS = {"16:9", "4:3", "1:1", "3:4", "9:16", "21:9"}
    SUPPORTED_RESOLUTIONS = {"480p", "720p", "1080p"}
    PROVIDER_OPTION_KEYS = {"web_search", "callback_url"}

    @classmethod
    def _get_provider_options(cls, request: VideoGenerateRequest) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            fields = ", ".join(sorted(unsupported))
            raise BusinessException(
                f"移动云MoMA Seedance 2.0不支持以下Provider参数：{fields}", 400
            )

        web_search = options.get("web_search")
        if web_search is not None and not isinstance(web_search, bool):
            raise BusinessException("web_search必须是布尔值", 400)

        callback_url = options.get("callback_url")
        if callback_url is not None:
            parsed = urlparse(callback_url) if isinstance(callback_url, str) else None
            if (
                parsed is None
                or parsed.scheme not in {"http", "https"}
                or not parsed.netloc
            ):
                raise BusinessException("callback_url必须是有效的HTTP或HTTPS地址", 400)
        return options

    @staticmethod
    def _validate_materials(
        request: VideoGenerateRequest, options: dict[str, Any]
    ) -> None:
        images = request.images
        first_frame_count = sum(image.role == "first_frame" for image in images)
        last_frame_count = sum(image.role == "last_frame" for image in images)
        reference_image_count = sum(image.role == "reference_image" for image in images)

        if len(images) > 9:
            raise BusinessException("移动云MoMA Seedance 2.0最多支持9张图片", 400)
        if len(request.videos) > 3:
            raise BusinessException("移动云MoMA Seedance 2.0最多支持3个参考视频", 400)
        if len(request.audios) > 3:
            raise BusinessException("移动云MoMA Seedance 2.0最多支持3个参考音频", 400)
        if len(images) + len(request.videos) + len(request.audios) > 12:
            raise BusinessException(
                "移动云MoMA Seedance 2.0单次最多支持12个参考素材", 400
            )
        if first_frame_count > 1:
            raise BusinessException("首帧图片最多只能传入一张", 400)
        if last_frame_count > 1:
            raise BusinessException("尾帧图片最多只能传入一张", 400)
        if last_frame_count and not first_frame_count:
            raise BusinessException("传入尾帧图片时，必须同时传入首帧图片", 400)
        if (first_frame_count or last_frame_count) and (
            reference_image_count or request.videos or request.audios
        ):
            raise BusinessException(
                "首尾帧控制不能与普通参考图片、参考视频或参考音频混用", 400
            )
        if request.audios and not (request.images or request.videos):
            raise BusinessException(
                "参考音频不能单独使用，必须同时提供图片或视频素材", 400
            )
        if options.get("web_search") and (
            request.images or request.videos or request.audios
        ):
            raise BusinessException("联网搜索仅支持纯文本生成", 400)

    @classmethod
    def _validate_request(cls, request: VideoGenerateRequest) -> dict[str, Any]:
        options = cls._get_provider_options(request)
        cls._validate_materials(request, options)

        if (
            request.resolution is not None
            and request.resolution not in cls.SUPPORTED_RESOLUTIONS
        ):
            values = ", ".join(sorted(cls.SUPPORTED_RESOLUTIONS))
            raise BusinessException(
                f"移动云MoMA Seedance 2.0不支持分辨率{request.resolution}；"
                f"支持的分辨率为：{values}",
                400,
            )
        if request.ratio is not None and request.ratio not in cls.SUPPORTED_RATIOS:
            values = ", ".join(sorted(cls.SUPPORTED_RATIOS))
            raise BusinessException(
                f"移动云MoMA Seedance 2.0不支持宽高比{request.ratio}；"
                f"支持的宽高比为：{values}",
                400,
            )
        if request.duration is not None and not 4 <= request.duration <= 15:
            raise BusinessException(
                "移动云MoMA Seedance 2.0视频时长必须在4到15秒之间", 400
            )
        if request.fps is not None:
            raise BusinessException("移动云MoMA Seedance 2.0当前不支持通用fps参数", 400)
        if request.guidance_scale is not None:
            raise BusinessException(
                "移动云MoMA Seedance 2.0当前不支持通用guidance_scale参数", 400
            )
        return options

    @staticmethod
    def _build_prompt(request: VideoGenerateRequest) -> str:
        parts = [request.prompt]
        if request.negative_prompt:
            parts.append(f"需要避免的内容：{request.negative_prompt}")
        return "\n".join(parts)

    @classmethod
    def _build_content(cls, request: VideoGenerateRequest) -> list[dict[str, Any]]:
        content: list[dict[str, Any]] = [
            {"type": "text", "text": cls._build_prompt(request)}
        ]
        for image in request.images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": image.url},
                    "role": image.role,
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
        return content

    @classmethod
    def build_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        params: dict[str, Any] = {
            "model": context.model_id,
            "content": cls._build_content(request),
        }

        for field_name in (
            "resolution",
            "ratio",
            "duration",
            "generate_audio",
            "watermark",
            "return_last_frame",
        ):
            value = getattr(request, field_name)
            if value is not None:
                params[field_name] = value
        if request.seed is not None and request.seed >= 0:
            params["seed"] = request.seed
        if options.get("web_search"):
            params["tools"] = [{"type": "web_search"}]
        callback_url = options.get("callback_url")
        if callback_url is not None:
            params["callback_url"] = callback_url.strip()
        return params
