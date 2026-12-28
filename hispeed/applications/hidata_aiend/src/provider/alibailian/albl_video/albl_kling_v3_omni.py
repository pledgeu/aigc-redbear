from typing import Any, ClassVar

from applications.hidata_aiend.src.provider.alibailian.albl_video.albl_kling_v3 import (
    AlblKlingV3,
)
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblKlingV3Omni:
    """阿里百炼可灵V3 Omni视频生成、参考与编辑请求构造器。"""

    model_code = "kling-v3-omni"
    uses_http_api = True
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {
        "multi_shot",
        "shot_type",
        "multi_prompt",
        "element_list",
        "video_type",
        "keep_original_sound",
    }

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        input_data: dict[str, Any] = {"prompt": request.prompt}
        media = cls._build_media(request, options)
        if media:
            input_data["media"] = media
        if options.get("element_list") is not None:
            input_data["element_list"] = options["element_list"]
        AlblKlingV3._add_multi_shot(input_data, options, request.duration or 5)

        has_video = bool(request.videos)
        has_frame = any(
            image.role in {"first_frame", "last_frame"} for image in request.images
        )
        parameters: dict[str, Any] = {
            "mode": AlblKlingV3._resolution_mode(request.resolution),
            "audio": False if has_video else bool(request.generate_audio),
            "watermark": bool(request.watermark),
        }
        if options.get("video_type") != "base":
            parameters["duration"] = request.duration or 5
        if not has_frame and options.get("video_type") != "base":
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
                "可灵V3 Omni不支持以下Provider参数：" + ", ".join(sorted(unsupported)),
                400,
            )
        if len(request.prompt) > 2500:
            raise BusinessException("可灵V3 Omni提示词不能超过2500个字符", 400)
        if request.audios:
            raise BusinessException("可灵V3 Omni不支持自定义音频素材", 400)
        if len(request.videos) > 1:
            raise BusinessException("可灵V3 Omni最多传入1个视频", 400)
        if request.videos and options.get("multi_shot") is True:
            raise BusinessException(
                "可灵V3 Omni传入视频时不支持multi_shot多镜头模式", 400
            )
        cls._validate_unsupported_common(request)
        cls._validate_options(options, request)
        cls._validate_media_combination(request, options)
        AlblKlingV3._validate_multi_shot(options, request.duration or 5)
        return options

    @staticmethod
    def _validate_unsupported_common(request: VideoGenerateRequest) -> None:
        if request.resolution not in {None, "720p", "1080p"}:
            raise BusinessException("可灵V3 Omni分辨率只支持720p或1080p", 400)
        if request.ratio is not None and request.ratio not in {"16:9", "9:16", "1:1"}:
            raise BusinessException("可灵V3 Omni宽高比只支持16:9、9:16或1:1", 400)
        if request.duration is not None and not 3 <= request.duration <= 15:
            raise BusinessException("可灵V3 Omni视频时长必须在3到15秒之间", 400)
        if request.negative_prompt is not None:
            raise BusinessException("可灵V3 Omni不支持negative_prompt", 400)
        if request.fps is not None:
            raise BusinessException("可灵V3 Omni固定输出24fps，不能设置fps", 400)
        if request.seed is not None:
            raise BusinessException("可灵V3 Omni不支持seed参数", 400)
        if request.guidance_scale is not None:
            raise BusinessException("可灵V3 Omni不支持guidance_scale参数", 400)
        if request.return_last_frame:
            raise BusinessException("可灵V3 Omni不支持返回视频尾帧", 400)

    @staticmethod
    def _validate_options(
        options: dict[str, Any], request: VideoGenerateRequest
    ) -> None:
        video_type = options.get("video_type")
        if request.videos and video_type not in {"feature", "base"}:
            raise BusinessException(
                "传入视频时必须通过provider_options.video_type指定feature或base",
                400,
            )
        if not request.videos and video_type is not None:
            raise BusinessException("没有视频素材时不能设置video_type", 400)
        keep_sound = options.get("keep_original_sound")
        if keep_sound not in {None, "yes", "no"}:
            raise BusinessException("keep_original_sound只支持yes或no", 400)
        if keep_sound is not None and not request.videos:
            raise BusinessException("keep_original_sound只有传入视频时才能设置", 400)
        elements = options.get("element_list")
        if elements is not None:
            if not isinstance(elements, list):
                raise BusinessException("element_list必须是数组", 400)
            for element in elements:
                if (
                    not isinstance(element, dict)
                    or set(element) != {"element_id"}
                    or isinstance(element["element_id"], bool)
                    or not isinstance(element["element_id"], int)
                    or element["element_id"] <= 0
                ):
                    raise BusinessException(
                        "element_list每项必须只包含正整数element_id", 400
                    )

    @classmethod
    def _validate_media_combination(
        cls, request: VideoGenerateRequest, options: dict[str, Any]
    ) -> None:
        roles = [image.role for image in request.images]
        refer_count = roles.count("reference_image")
        element_count = len(options.get("element_list") or [])
        video_type = options.get("video_type")
        has_first = "first_frame" in roles
        has_last = "last_frame" in roles
        if len(roles) != refer_count + int(has_first) + int(has_last):
            raise BusinessException("可灵V3 Omni图片角色存在重复或非法组合", 400)
        if not request.videos:
            frame_mode = roles in (["first_frame"], ["first_frame", "last_frame"])
            reference_mode = refer_count == len(roles)
            valid = (frame_mode and element_count <= 3) or (
                reference_mode and refer_count + element_count <= 7
            )
            if not valid:
                raise BusinessException("可灵V3 Omni图片素材组合不受支持", 400)
        elif video_type == "feature":
            valid = (
                refer_count == len(roles) and refer_count + element_count <= 4
            ) or (roles == ["first_frame"] and element_count <= 3)
            if not valid:
                raise BusinessException(
                    "feature视频只支持单独使用、搭配参考图或搭配单首帧", 400
                )
            if request.duration is not None and request.duration > 10:
                raise BusinessException("feature视频生成时长不能超过10秒", 400)
        else:
            valid = not roles or (
                refer_count == len(roles) and refer_count + element_count <= 4
            )
            if not valid:
                raise BusinessException("base视频只支持单独使用或搭配参考图", 400)
            if request.duration is not None:
                raise BusinessException(
                    "base视频编辑沿用原视频时长，不能设置duration", 400
                )
        has_frame = has_first or has_last
        if has_frame and request.ratio is not None:
            raise BusinessException("首帧模式会沿用图片比例，不能设置ratio", 400)
        if video_type == "base" and request.ratio is not None:
            raise BusinessException("base视频编辑沿用原视频比例，不能设置ratio", 400)
        if request.videos and request.generate_audio is True:
            raise BusinessException("传入base或feature视频时audio必须为false", 400)

    @staticmethod
    def _build_media(
        request: VideoGenerateRequest, options: dict[str, Any]
    ) -> list[dict[str, Any]]:
        media: list[dict[str, Any]] = []
        if request.videos:
            video_item: dict[str, Any] = {
                "type": options["video_type"],
                "url": request.videos[0],
            }
            if options.get("keep_original_sound") is not None:
                video_item["keep_original_sound"] = options["keep_original_sound"]
            media.append(video_item)
        role_mapping = {"reference_image": "refer"}
        media.extend(
            {
                "type": role_mapping.get(image.role, image.role),
                "url": image.url,
            }
            for image in request.images
        )
        return media
