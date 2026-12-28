from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblWan30Video:
    """Wan 3.0 standard model, using the existing BaiLian credentials."""

    model_code = "wan3-0-video"
    uses_http_api = True
    http_submit_path = "/services/aigc/video-generation/video-synthesis"
    RATIOS: ClassVar[set[str]] = {"adaptive", "16:9", "4:3", "1:1", "3:4", "9:16"}

    @classmethod
    def build_params(
        cls,
        request: VideoGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        if set(options) - {"prompt_extend"}:
            raise BusinessException("Wan 3.0仅支持prompt_extend扩展参数", 400)
        if "prompt_extend" in options and not isinstance(
            options["prompt_extend"], bool
        ):
            raise BusinessException("prompt_extend必须是布尔值", 400)
        if request.resolution not in {None, "480p", "720p", "1080p"}:
            raise BusinessException("Wan 3.0仅支持480p、720p、1080p", 400)
        if request.ratio is not None and request.ratio not in cls.RATIOS:
            raise BusinessException("Wan 3.0不支持该视频比例", 400)
        if request.duration is not None and not 2 <= request.duration <= 30:
            raise BusinessException("Wan 3.0视频时长必须为2到30秒", 400)
        if request.fps not in (None, 30):
            raise BusinessException("Wan 3.0固定输出30fps", 400)
        if request.guidance_scale is not None or request.return_last_frame:
            raise BusinessException("Wan 3.0不支持guidance_scale或返回尾帧", 400)
        first = sum(image.role == "first_frame" for image in request.images)
        last = sum(image.role == "last_frame" for image in request.images)
        refs = sum(image.role == "reference_image" for image in request.images)
        if first > 1 or last > 1 or (last and not first):
            raise BusinessException("首尾帧各限1张，尾帧必须与首帧同时提供", 400)
        if (first or last) and (refs or request.videos or request.audios):
            raise BusinessException("Wan 3.0首尾帧不能与参考素材混用", 400)
        if refs > 10 or len(request.videos) > 5 or len(request.audios) > 5:
            raise BusinessException("Wan 3.0最多10张参考图、5段视频、5段音频", 400)
        if len(request.images) + len(request.videos) + len(request.audios) > 20:
            raise BusinessException("Wan 3.0最多支持20个参考素材", 400)
        if any(image.url.startswith("asset://") for image in request.images):
            raise BusinessException("Wan 3.0不支持火山人像资产URI", 400)
        prompt = request.prompt
        if request.negative_prompt:
            prompt += "\n需要避免的内容：" + request.negative_prompt
        if len(prompt) > 20000:
            raise BusinessException("Wan 3.0提示词总长度不能超过20000字符", 400)
        input_data: dict[str, Any] = {"prompt": prompt}
        media = [{"type": image.role, "url": image.url} for image in request.images]
        media.extend({"type": "reference_video", "url": url} for url in request.videos)
        media.extend({"type": "reference_audio", "url": url} for url in request.audios)
        if media:
            input_data["media"] = media
        parameters: dict[str, Any] = dict(options)
        for key, value in (
            ("resolution", request.resolution.upper() if request.resolution else None),
            ("ratio", request.ratio),
            ("duration", request.duration),
            ("audio", request.generate_audio),
            ("watermark", request.watermark),
            ("seed", request.seed),
        ):
            if value is not None:
                parameters[key] = value
        return {
            "model": context.model_id,
            "input": input_data,
            "parameters": parameters,
        }
