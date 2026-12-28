from typing import Any
from urllib.parse import urlparse

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class HsfzSeedance25:
    """
    火山方舟 Doubao Seedance 2.5 视频模型参数适配器。

    该类只负责火山方舟 Seedance 2.5 的官方任务参数，不与移动云 MOMA、
    Oasis 等兼容层混用。虚拟人像资产沿用方舟平台支持的 asset://asset-...
    引用形态，后端会在进入 AIEnd 前校验资产归属与 provider 匹配。
    """

    model_code = "doubao-seedance-2-5"

    SUPPORTED_RATIOS = {
        "adaptive",
        "16:9",
        "4:3",
        "1:1",
        "3:4",
        "9:16",
        "21:9",
    }

    SUPPORTED_RESOLUTIONS = {
        "480p",
        "720p",
        "1080p",
        "4k",
    }

    PROVIDER_OPTION_KEYS = {
        "web_search",
        "safety_identifier",
        "execution_expires_after",
        "priority",
        "camera_fixed",
        "frames",
        "callback_url",
    }

    @staticmethod
    def _is_reference_to_video(request: VideoGenerateRequest) -> bool:
        return (
            any(image.role == "reference_image" for image in request.images)
            or bool(request.videos)
            or bool(request.audios)
        )

    @classmethod
    def _get_provider_options(
        cls,
        request: VideoGenerateRequest,
    ) -> dict[str, Any]:
        provider_options = dict(request.provider_options or {})
        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))
            raise BusinessException(
                message=f"火山方舟 Seedance 2.5 不支持以下 provider 参数：{field_names}",
                status_code=400,
            )

        for field_name in (
            "web_search",
            "camera_fixed",
        ):
            value = provider_options.get(field_name)
            if value is not None and not isinstance(value, bool):
                raise BusinessException(
                    message=f"{field_name} 必须是布尔值",
                    status_code=400,
                )

        safety_identifier = provider_options.get("safety_identifier")
        if safety_identifier is not None:
            if not isinstance(safety_identifier, str) or not safety_identifier.strip():
                raise BusinessException(
                    message="safety_identifier 必须是非空字符串",
                    status_code=400,
                )
            if len(safety_identifier.strip()) > 64:
                raise BusinessException(
                    message="safety_identifier 过长",
                    status_code=400,
                )

        callback_url = provider_options.get("callback_url")
        if callback_url is not None:
            parsed_callback_url = (
                urlparse(callback_url) if isinstance(callback_url, str) else None
            )
            if (
                parsed_callback_url is None
                or parsed_callback_url.scheme not in {"http", "https"}
                or not parsed_callback_url.netloc
            ):
                raise BusinessException(
                    message="callback_url 必须是有效的 HTTP 或 HTTPS 地址",
                    status_code=400,
                )

        for field_name in (
            "execution_expires_after",
            "priority",
            "frames",
        ):
            value = provider_options.get(field_name)
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool):
                raise BusinessException(
                    message=f"{field_name} 必须是整数",
                    status_code=400,
                )

        execution_expires_after = provider_options.get("execution_expires_after")
        if execution_expires_after is not None and not (
            3600 <= execution_expires_after <= 259200
        ):
            raise BusinessException(
                message="execution_expires_after 必须在 3600 到 259200 之间",
                status_code=400,
            )

        priority = provider_options.get("priority")
        if priority is not None and not 0 <= priority <= 9:
            raise BusinessException(
                message="priority 必须在 0 到 9 之间",
                status_code=400,
            )

        frames = provider_options.get("frames")
        if frames is not None and frames <= 0:
            raise BusinessException(
                message="frames 必须大于 0",
                status_code=400,
            )

        return provider_options

    @staticmethod
    def _validate_materials(
        request: VideoGenerateRequest,
        provider_options: dict[str, Any],
        *,
        allow_audio_only: bool = False,
    ) -> None:
        images = request.images
        first_frame_count = sum(image.role == "first_frame" for image in images)
        last_frame_count = sum(image.role == "last_frame" for image in images)
        reference_image_count = sum(image.role == "reference_image" for image in images)
        ark_portrait_assets = [
            image for image in images if image.url.startswith("asset://asset-")
        ]

        if any(image.role != "reference_image" for image in ark_portrait_assets):
            raise BusinessException(
                message="方舟人像资产只能作为参考图使用",
                status_code=400,
            )

        if len(images) > 30:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 最多支持 30 张图片",
                status_code=400,
            )

        if len(request.videos) > 10:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 最多支持 10 个参考视频",
                status_code=400,
            )

        if len(request.audios) > 10:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 最多支持 10 个参考音频",
                status_code=400,
            )

        material_count = len(images) + len(request.videos) + len(request.audios)
        if material_count > 50:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 单次最多支持 50 个参考素材",
                status_code=400,
            )

        if first_frame_count > 1:
            raise BusinessException(
                message="首帧图片最多只能传入一张",
                status_code=400,
            )

        if last_frame_count > 1:
            raise BusinessException(
                message="尾帧图片最多只能传入一张",
                status_code=400,
            )

        if last_frame_count and not first_frame_count:
            raise BusinessException(
                message="传入尾帧图片时，必须同时传入首帧图片",
                status_code=400,
            )

        has_frame_control = first_frame_count > 0 or last_frame_count > 0
        if has_frame_control and (
            reference_image_count > 0 or request.videos or request.audios
        ):
            raise BusinessException(
                message=("首尾帧控制不能与普通参考图片、参考视频或参考音频混用"),
                status_code=400,
            )

        if not allow_audio_only and request.audios and not (request.images or request.videos):
            raise BusinessException(
                message="参考音频不能单独使用，必须同时提供图片或视频素材",
                status_code=400,
            )

        if provider_options.get("web_search") and material_count > 0:
            raise BusinessException(
                message="火山方舟联网搜索仅支持纯文本生成",
                status_code=400,
            )

        if provider_options.get("camera_fixed") and not images:
            raise BusinessException(
                message="camera_fixed 仅支持图生视频模式",
                status_code=400,
            )

    @classmethod
    def _validate_request(
        cls,
        request: VideoGenerateRequest,
        *,
        allow_audio_only: bool = False,
    ) -> dict[str, Any]:
        provider_options = cls._get_provider_options(request)
        cls._validate_materials(
            request=request,
            provider_options=provider_options,
            allow_audio_only=allow_audio_only,
        )

        if (
            request.resolution is not None
            and request.resolution not in cls.SUPPORTED_RESOLUTIONS
        ):
            supported_values = ", ".join(sorted(cls.SUPPORTED_RESOLUTIONS))
            raise BusinessException(
                message=(
                    "火山方舟 Seedance 2.5 不支持分辨率 "
                    f"{request.resolution}，支持的分辨率为：{supported_values}"
                ),
                status_code=400,
            )

        if request.ratio is not None and request.ratio not in cls.SUPPORTED_RATIOS:
            supported_values = ", ".join(sorted(cls.SUPPORTED_RATIOS))
            raise BusinessException(
                message=(
                    "火山方舟 Seedance 2.5 不支持宽高比 "
                    f"{request.ratio}，支持的宽高比为：{supported_values}"
                ),
                status_code=400,
            )

        if request.duration is not None and not 4 <= request.duration <= 30:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 视频时长必须在 4 到 30 秒之间",
                status_code=400,
            )

        if request.fps is not None:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 当前不支持通用 fps 参数",
                status_code=400,
            )

        if request.guidance_scale is not None:
            raise BusinessException(
                message="火山方舟 Seedance 2.5 当前不支持通用 guidance_scale 参数",
                status_code=400,
            )

        frames = provider_options.get("frames")
        if frames is not None and request.duration is not None:
            raise BusinessException(
                message="duration 和 frames 不能同时设置",
                status_code=400,
            )

        return provider_options

    @staticmethod
    def _build_prompt(
        request: VideoGenerateRequest,
    ) -> str:
        prompt_parts = [request.prompt]

        if request.negative_prompt:
            prompt_parts.append(f"需要避免的内容：{request.negative_prompt}")

        return "\n".join(prompt_parts)

    @classmethod
    def _build_content(
        cls,
        request: VideoGenerateRequest,
    ) -> list[dict[str, Any]]:
        content: list[dict[str, Any]] = [
            {
                "type": "text",
                "text": cls._build_prompt(request),
            }
        ]

        for image in request.images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {
                        "url": image.url,
                    },
                    "role": image.role,
                }
            )

        for video_url in request.videos:
            content.append(
                {
                    "type": "video_url",
                    "video_url": {
                        "url": video_url,
                    },
                    "role": "reference_video",
                }
            )

        for audio_url in request.audios:
            content.append(
                {
                    "type": "audio_url",
                    "audio_url": {
                        "url": audio_url,
                    },
                    "role": "reference_audio",
                }
            )

        return content

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        provider_options = cls._validate_request(request)

        params: dict[str, Any] = {
            "model": context.model_id,
            "content": cls._build_content(request),
        }

        if request.resolution is not None:
            params["resolution"] = request.resolution

        if request.ratio is not None:
            params["ratio"] = request.ratio

        if request.duration is not None:
            params["duration"] = request.duration

        if request.seed is not None and request.seed >= 0:
            params["seed"] = request.seed

        if request.generate_audio is not None:
            params["generate_audio"] = request.generate_audio

        if request.watermark is not None:
            params["watermark"] = request.watermark

        if request.return_last_frame is not None:
            params["return_last_frame"] = request.return_last_frame

        callback_url = provider_options.get("callback_url")
        if callback_url is not None:
            params["callback_url"] = callback_url.strip()

        for field_name in (
            "execution_expires_after",
            "priority",
            "frames",
        ):
            value = provider_options.get(field_name)
            if value is not None:
                params[field_name] = value

        if provider_options.get(
            "camera_fixed"
        ) is not None and not cls._is_reference_to_video(request):
            params["camera_fixed"] = provider_options["camera_fixed"]

        safety_identifier = provider_options.get("safety_identifier")
        if safety_identifier is not None:
            params["safety_identifier"] = safety_identifier.strip()

        if provider_options.get("web_search"):
            params["tools"] = [
                {
                    "type": "web_search",
                }
            ]

        return params
