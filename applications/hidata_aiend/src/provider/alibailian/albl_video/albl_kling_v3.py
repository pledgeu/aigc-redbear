from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblKlingV3:
    """阿里百炼可灵V3视频生成请求构造器。"""

    model_code = "kling-v3"
    uses_http_api = True
    SUPPORTED_RATIOS: ClassVar[set[str]] = {"16:9", "9:16", "1:1"}
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {
        "multi_shot",
        "shot_type",
        "multi_prompt",
    }

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        input_data: dict[str, Any] = {"prompt": request.prompt}
        media = [{"type": image.role, "url": image.url} for image in request.images]
        if media:
            input_data["media"] = media
        cls._add_multi_shot(input_data, options, request.duration or 5)

        parameters: dict[str, Any] = {
            "mode": cls._resolution_mode(request.resolution),
            "duration": request.duration or 5,
            "audio": bool(request.generate_audio),
            "watermark": bool(request.watermark),
        }
        if not media:
            parameters["aspect_ratio"] = request.ratio or "16:9"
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
                "可灵V3不支持以下Provider参数：" + ", ".join(sorted(unsupported)),
                400,
            )
        if len(request.prompt) > 2500:
            raise BusinessException("可灵V3提示词不能超过2500个字符", 400)
        if request.videos or request.audios:
            raise BusinessException("可灵V3不能传入视频或音频素材", 400)
        roles = [image.role for image in request.images]
        if roles not in ([], ["first_frame"], ["first_frame", "last_frame"]):
            raise BusinessException(
                "可灵V3图片只支持单首帧，或首帧加尾帧且必须按顺序传入",
                400,
            )
        cls._validate_common_parameters(request, bool(roles))
        cls._validate_multi_shot(options, request.duration or 5)
        return options

    @classmethod
    def _validate_common_parameters(
        cls, request: VideoGenerateRequest, has_frames: bool
    ) -> None:
        if request.resolution not in {None, "720p", "1080p"}:
            raise BusinessException("可灵V3分辨率只支持720p或1080p", 400)
        if request.ratio is not None and request.ratio not in cls.SUPPORTED_RATIOS:
            raise BusinessException("可灵V3宽高比只支持16:9、9:16或1:1", 400)
        if has_frames and request.ratio is not None:
            raise BusinessException("可灵V3首帧模式会沿用图片比例，不能设置ratio", 400)
        if request.duration is not None and not 3 <= request.duration <= 15:
            raise BusinessException("可灵V3视频时长必须在3到15秒之间", 400)
        if request.negative_prompt is not None:
            raise BusinessException("可灵V3不支持negative_prompt", 400)
        if request.fps is not None:
            raise BusinessException("可灵V3固定输出24fps，不能设置fps", 400)
        if request.seed is not None:
            raise BusinessException("可灵V3不支持seed参数", 400)
        if request.guidance_scale is not None:
            raise BusinessException("可灵V3不支持guidance_scale参数", 400)
        if request.return_last_frame:
            raise BusinessException("可灵V3不支持返回视频尾帧", 400)

    @staticmethod
    def _resolution_mode(resolution: str | None) -> str:
        return "std" if resolution == "720p" else "pro"

    @staticmethod
    def _validate_multi_shot(options: dict[str, Any], duration: int) -> None:
        multi_shot = options.get("multi_shot", False)
        if not isinstance(multi_shot, bool):
            raise BusinessException("multi_shot必须是布尔值", 400)
        shot_type = options.get("shot_type")
        multi_prompt = options.get("multi_prompt")
        if not multi_shot:
            if shot_type is not None or multi_prompt is not None:
                raise BusinessException(
                    "只有multi_shot=true时才能设置shot_type或multi_prompt", 400
                )
            return
        if shot_type not in {"intelligence", "customize"}:
            raise BusinessException(
                "多镜头模式的shot_type必须是intelligence或customize", 400
            )
        if shot_type == "intelligence":
            if multi_prompt is not None:
                raise BusinessException("智能分镜模式不能设置multi_prompt", 400)
            return
        if not isinstance(multi_prompt, list) or not 1 <= len(multi_prompt) <= 6:
            raise BusinessException("自定义分镜必须包含1到6个multi_prompt", 400)
        for expected_index, item in enumerate(multi_prompt, start=1):
            if not isinstance(item, dict) or set(item) != {
                "index",
                "prompt",
                "duration",
            }:
                raise BusinessException(
                    "每个multi_prompt必须只包含index、prompt和duration", 400
                )
            prompt = item["prompt"]
            segment_duration = item["duration"]
            if item["index"] != expected_index:
                raise BusinessException("multi_prompt的index必须从1连续递增", 400)
            if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 512:
                raise BusinessException("分镜提示词必须为1到512个字符", 400)
            if (
                isinstance(segment_duration, bool)
                or not isinstance(segment_duration, int)
                or not 1 <= segment_duration <= duration
            ):
                raise BusinessException("分镜时长必须在1秒到视频总时长之间", 400)

    @staticmethod
    def _add_multi_shot(
        input_data: dict[str, Any], options: dict[str, Any], duration: int
    ) -> None:
        if not options.get("multi_shot", False):
            return
        input_data["multi_shot"] = True
        input_data["shot_type"] = options["shot_type"]
        if options["shot_type"] == "customize":
            input_data["multi_prompt"] = options["multi_prompt"]
