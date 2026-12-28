from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.provider_schema import (
    ProviderContext,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
)
from applications.hidata_aiend.src.utils.exception import (
    BusinessException,
)


class HappyHorse10Edit:
    """
    HappyHorse 1.0 视频编辑模型。

    该文件独立负责：
    - 模型能力定义
    - 待编辑视频校验
    - 参考图片校验
    - Provider特有参数校验
    - DashScope请求参数构造
    """

    model_code = "happyhorse-1-0-video-edit"

    SUPPORTED_RESOLUTIONS: ClassVar[set[str]] = {
        "720p",
        "1080p",
    }

    SUPPORTED_RATIOS: ClassVar[set[str]] = {
        "16:9",
        "9:16",
        "1:1",
        "4:3",
        "3:4",
        "4:5",
        "5:4",
        "9:21",
        "21:9",
    }

    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {
        "prompt_extend",
        "audio_setting",
    }

    SUPPORTED_AUDIO_SETTINGS: ClassVar[set[str]] = {
        "auto",
        "origin",
    }

    @classmethod
    def _get_provider_options(
        cls,
        request: VideoGenerateRequest,
    ) -> dict[str, Any]:
        """
        校验HappyHorse视频编辑特有参数。
        """
        provider_options = dict(request.provider_options or {})

        unsupported_keys = set(provider_options) - cls.PROVIDER_OPTION_KEYS

        if unsupported_keys:
            field_names = ", ".join(sorted(unsupported_keys))

            raise BusinessException(
                message=(f"HappyHorse不支持以下Provider参数：{field_names}"),
                status_code=400,
            )

        prompt_extend = provider_options.get("prompt_extend")

        if prompt_extend is not None and not isinstance(prompt_extend, bool):
            raise BusinessException(
                message="prompt_extend必须是布尔值",
                status_code=400,
            )

        audio_setting = provider_options.get("audio_setting")

        if (
            audio_setting is not None
            and audio_setting not in cls.SUPPORTED_AUDIO_SETTINGS
        ):
            raise BusinessException(
                message=("audio_setting只支持auto或origin"),
                status_code=400,
            )

        return provider_options

    @classmethod
    def _validate_common_parameters(
        cls,
        request: VideoGenerateRequest,
    ) -> None:
        """
        校验HappyHorse 1.0视频编辑通用参数。
        """
        if (
            request.resolution is not None
            and request.resolution not in cls.SUPPORTED_RESOLUTIONS
        ):
            supported_values = ", ".join(sorted(cls.SUPPORTED_RESOLUTIONS))

            raise BusinessException(
                message=(
                    "HappyHorse不支持分辨率"
                    f"{request.resolution}；"
                    "支持的分辨率为："
                    f"{supported_values}"
                ),
                status_code=400,
            )

        if request.ratio is not None and request.ratio not in cls.SUPPORTED_RATIOS:
            supported_values = ", ".join(sorted(cls.SUPPORTED_RATIOS))

            raise BusinessException(
                message=(
                    "HappyHorse不支持宽高比"
                    f"{request.ratio}；"
                    "支持的宽高比为："
                    f"{supported_values}"
                ),
                status_code=400,
            )

        if request.duration is not None and not 3 <= request.duration <= 15:
            raise BusinessException(
                message=("HappyHorse视频时长必须在3到15秒之间"),
                status_code=400,
            )

        if request.fps is not None:
            raise BusinessException(
                message=("HappyHorse当前不支持通用fps参数"),
                status_code=400,
            )

        if request.guidance_scale is not None:
            raise BusinessException(
                message=("HappyHorse当前不支持guidance_scale参数"),
                status_code=400,
            )

        if request.return_last_frame is True:
            raise BusinessException(
                message=("HappyHorse当前不支持返回视频尾帧"),
                status_code=400,
            )

        if request.audios:
            raise BusinessException(
                message=("HappyHorse当前不支持自定义音频素材输入"),
                status_code=400,
            )

        if request.generate_audio is False:
            raise BusinessException(
                message=("HappyHorse当前不支持通过generate_audio关闭原生音频"),
                status_code=400,
            )

    @staticmethod
    def _validate_model_parameters(
        request: VideoGenerateRequest,
        provider_options: dict[str, Any],
    ) -> None:
        """
        校验HappyHorse 1.0视频编辑专属参数。
        """
        if len(request.videos) != 1:
            raise BusinessException(
                message=("HappyHorse视频编辑模型必须传入且只能传入一个待编辑视频"),
                status_code=400,
            )

        if len(request.images) > 5:
            raise BusinessException(
                message=("HappyHorse视频编辑模型最多支持5张参考图片"),
                status_code=400,
            )

        invalid_roles = [
            image.role for image in request.images if image.role != "reference_image"
        ]

        if invalid_roles:
            raise BusinessException(
                message=("HappyHorse视频编辑参考图片的role必须全部为reference_image"),
                status_code=400,
            )

        if request.ratio is not None:
            raise BusinessException(
                message=("HappyHorse视频编辑模型不支持ratio参数"),
                status_code=400,
            )

        if request.duration is not None:
            raise BusinessException(
                message=(
                    "HappyHorse视频编辑模型不支持duration参数，输出时长由输入视频决定"
                ),
                status_code=400,
            )

        audio_setting = provider_options.get("audio_setting")

        if request.generate_audio is not None and audio_setting is not None:
            raise BusinessException(
                message=("generate_audio不能和audio_setting同时传入"),
                status_code=400,
            )

    @classmethod
    def _validate_request(
        cls,
        request: VideoGenerateRequest,
    ) -> dict[str, Any]:
        """
        执行当前模型的完整请求校验。
        """
        cls._validate_common_parameters(request)

        provider_options = cls._get_provider_options(request)

        cls._validate_model_parameters(
            request=request,
            provider_options=provider_options,
        )

        return provider_options

    @staticmethod
    def _build_media(
        request: VideoGenerateRequest,
    ) -> list[dict[str, str]]:
        """
        构造待编辑视频及参考图片媒体参数。
        """
        media: list[dict[str, str]] = [
            {
                "type": "video",
                "url": request.videos[0],
            }
        ]

        for image in request.images:
            media.append(
                {
                    "type": "reference_image",
                    "url": image.url,
                }
            )

        return media

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        """
        构造HappyHorse 1.0视频编辑请求参数。
        """
        provider_options = cls._validate_request(request)

        params: dict[str, Any] = {
            "model": context.model_id,
            "prompt": request.prompt,
            "media": cls._build_media(request),
        }

        if request.negative_prompt is not None:
            params["negative_prompt"] = request.negative_prompt

        if request.resolution is not None:
            params["resolution"] = request.resolution.upper()

        # 视频编辑不传递ratio。
        # 输出比例由待编辑视频决定。

        # 视频编辑不传递duration。
        # 输出时长由待编辑视频决定。

        if request.seed is not None and request.seed >= 0:
            params["seed"] = request.seed

        if request.watermark is not None:
            params["watermark"] = request.watermark

        prompt_extend = provider_options.get("prompt_extend")

        if prompt_extend is not None:
            params["prompt_extend"] = prompt_extend

        audio_setting = provider_options.get("audio_setting")

        if audio_setting is not None:
            params["audio_setting"] = audio_setting

        return params
