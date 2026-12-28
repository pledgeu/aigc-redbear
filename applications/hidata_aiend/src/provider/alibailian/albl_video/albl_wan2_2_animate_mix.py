from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblWan22AnimateMix:
    """阿里百炼Wan2.2 Animate Mix视频换人请求构造器。"""

    model_code = "wan2-2-animate-mix"
    uses_http_api = True
    http_submit_path = "/services/aigc/image2video/video-synthesis"
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {"mode", "check_image"}

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        input_data: dict[str, Any] = {
            "image_url": request.images[0].url,
            "video_url": request.videos[0],
            "watermark": bool(request.watermark),
        }
        parameters: dict[str, Any] = {"mode": options.get("mode", "wan-std")}
        if "check_image" in options:
            parameters["check_image"] = options["check_image"]
        return {
            "model": context.model_id,
            "input": input_data,
            "parameters": parameters,
        }

    @classmethod
    def _validate_request(cls, request: VideoGenerateRequest) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            raise BusinessException(
                "Wan2.2 Animate Mix不支持以下Provider参数："
                + ", ".join(sorted(unsupported)),
                400,
            )
        if len(request.images) != 1 or request.images[0].role != "reference_image":
            raise BusinessException(
                "Wan2.2 Animate Mix必须传入1张reference_image人物图片", 400
            )
        if len(request.videos) != 1:
            raise BusinessException("Wan2.2 Animate Mix必须传入1段参考视频", 400)
        if not request.images[0].url.isascii() or not request.videos[0].isascii():
            raise BusinessException(
                "Wan2.2 Animate Mix素材URL不能包含未编码的非ASCII字符", 400
            )
        if request.audios:
            raise BusinessException("Wan2.2 Animate Mix不支持音频素材", 400)
        cls._validate_common_parameters(request)
        cls._validate_options(options)
        return options

    @staticmethod
    def _validate_common_parameters(request: VideoGenerateRequest) -> None:
        if request.negative_prompt is not None:
            raise BusinessException("Wan2.2 Animate Mix不支持negative_prompt", 400)
        if request.resolution not in {None, "720p"}:
            raise BusinessException("Wan2.2 Animate Mix固定输出720p视频", 400)
        if request.ratio is not None:
            raise BusinessException(
                "Wan2.2 Animate Mix沿用参考视频比例，不能设置ratio", 400
            )
        if request.duration is not None:
            raise BusinessException(
                "Wan2.2 Animate Mix沿用参考视频时长，不能设置duration", 400
            )
        if request.fps is not None:
            raise BusinessException("Wan2.2 Animate Mix不支持fps参数", 400)
        if request.seed is not None:
            raise BusinessException("Wan2.2 Animate Mix不支持seed参数", 400)
        if request.guidance_scale is not None:
            raise BusinessException("Wan2.2 Animate Mix不支持guidance_scale参数", 400)
        if request.generate_audio is not None:
            raise BusinessException("Wan2.2 Animate Mix不支持generate_audio参数", 400)
        if request.return_last_frame:
            raise BusinessException("Wan2.2 Animate Mix不支持返回视频尾帧", 400)

    @staticmethod
    def _validate_options(options: dict[str, Any]) -> None:
        mode = options.get("mode", "wan-std")
        if mode not in {"wan-std", "wan-pro"}:
            raise BusinessException("mode只支持wan-std或wan-pro", 400)
        check_image = options.get("check_image")
        if check_image is not None and not isinstance(check_image, bool):
            raise BusinessException("check_image必须是布尔值", 400)
