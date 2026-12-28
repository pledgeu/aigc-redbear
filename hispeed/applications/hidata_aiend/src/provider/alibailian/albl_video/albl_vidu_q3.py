from typing import Any

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblViduQ3:
    """Build DashScope Vidu Q3 requests for the selected generation mode."""

    FRAME_ROLES = {
        f"vidu-q3-{tier}-{mode}": roles
        for tier in ("pro", "turbo")
        for mode, roles in (
            ("t2v", ()),
            ("i2v", ("first_frame",)),
            ("first-last", ("first_frame", "last_frame")),
        )
    }
    # DashScope requires these exact pixel sizes (including 1808 for 1080P square).
    TEXT_SIZES = {
        "540p": {
            "16:9": "1024*576",
            "9:16": "576*1024",
            "1:1": "1024*1024",
            "4:3": "1024*768",
            "3:4": "768*1024",
        },
        "720p": {
            "16:9": "1280*720",
            "9:16": "720*1280",
            "1:1": "1280*1280",
            "4:3": "1280*960",
            "3:4": "960*1280",
        },
        "1080p": {
            "16:9": "1920*1080",
            "9:16": "1080*1920",
            "1:1": "1808*1808",
            "4:3": "1920*1440",
            "3:4": "1440*1920",
        },
    }

    @classmethod
    def build_params(
        cls, request: VideoGenerateRequest, context: ProviderContext
    ) -> dict[str, Any]:
        if request.videos or request.audios:
            raise BusinessException("Vidu Q3 仅接受文本和帧图片", 400)
        if len(request.prompt) > 5000:
            raise BusinessException("Vidu Q3 提示词最多 5000 个字符", 400)
        # Canvas includes its default frame rate in saved video nodes.
        if request.fps not in (None, 24):
            raise BusinessException("Vidu Q3 固定输出 24fps", 400)
        if (
            request.negative_prompt is not None
            or request.guidance_scale is not None
            or request.return_last_frame
            or request.provider_options
        ):
            raise BusinessException(
                "Vidu Q3 不支持负向提示词、引导强度、返回尾帧或扩展参数", 400
            )

        resolution = request.resolution or "720p"
        if resolution not in cls.TEXT_SIZES:
            raise BusinessException("Vidu Q3 分辨率支持 540p、720p、1080p", 400)
        duration = request.duration or 5
        if not 1 <= duration <= 16:
            raise BusinessException("Vidu Q3 视频时长须为 1 至 16 秒", 400)
        parameters: dict[str, Any] = {
            "resolution": resolution.upper(),
            "duration": duration,
            "watermark": bool(request.watermark),
            "audio": bool(request.generate_audio),
        }
        if request.seed is not None and request.seed >= 0:
            parameters["seed"] = request.seed

        input_data: dict[str, Any] = {"prompt": request.prompt}
        roles = cls.FRAME_ROLES[context.model_code]
        frames = {image.role: image.url for image in request.images}
        if len(request.images) != len(roles) or set(frames) != set(roles):
            raise BusinessException(
                f"Vidu Q3 当前模式要求的帧图片为 {', '.join(roles) or '无'}", 400
            )
        if roles:
            if request.ratio is not None:
                raise BusinessException("Vidu Q3 图生视频沿用首帧比例", 400)
            if any(url.startswith("asset://") for url in frames.values()):
                raise BusinessException(
                    "Vidu Q3 帧图片须使用可访问的 HTTP(S) 地址", 400
                )
            input_data["media"] = [
                {"type": "image", "url": frames[role]} for role in roles
            ]
        else:
            size = cls.TEXT_SIZES[resolution].get(request.ratio or "16:9")
            if not size:
                raise BusinessException(
                    "Vidu Q3 视频比例支持 16:9、9:16、1:1、4:3、3:4", 400
                )
            parameters["size"] = size
        return {
            "model": context.model_id,
            "input": input_data,
            "parameters": parameters,
        }
