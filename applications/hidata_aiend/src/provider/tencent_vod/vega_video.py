"""Vega Pro constraints for the VOD CreateAigcVideoTask transport."""
from applications.hidata_aiend.src.utils.exception import BusinessException


VEGA_VIDEO_MODELS = {
    "wand-vega-video-1-0-pro": ("wand-vega-video", "1.0-pro"),
    "wand-vega-video-1-5-pro": ("wand-vega-video", "1.5-pro"),
}
VEGA_RATIOS = {"21:9", "16:9", "4:3", "1:1", "3:4", "9:16", "adaptive"}


def build_vega_params(request, context):
    newer = context.model_code == "wand-vega-video-1-5-pro"
    maximum_duration = 30 if newer else 15
    resolutions = {"720p", "1080p", "2k", "4k"}
    if not newer:
        resolutions.add("480p")
    duration = request.duration if request.duration is not None else 5
    resolution = request.resolution or "720p"
    if not 4 <= duration <= maximum_duration:
        raise BusinessException(f"Vega Pro当前版本生成时长须为4至{maximum_duration}秒", 400)
    if resolution not in resolutions:
        raise BusinessException("Vega Pro当前版本不支持该分辨率", 400)
    if request.ratio is not None and request.ratio not in VEGA_RATIOS:
        raise BusinessException("Vega Pro不支持该画幅比例", 400)
    if request.fps is not None or request.guidance_scale is not None or request.return_last_frame:
        raise BusinessException("Vega Pro当前接入不支持fps、guidance_scale或return_last_frame", 400)
    maximum_images, maximum_clips, maximum_materials = (30, 10, 50) if newer else (9, 3, 15)
    if len(request.images) > maximum_images or len(request.videos) > maximum_clips or len(request.audios) > maximum_clips:
        raise BusinessException(f"Vega Pro当前版本最多{maximum_images}张图片、{maximum_clips}段视频和{maximum_clips}段音频", 400)
    if len(request.images) + len(request.videos) + len(request.audios) > maximum_materials:
        raise BusinessException(f"Vega Pro当前版本最多{maximum_materials}个参考素材", 400)
    first = sum(image.role == "first_frame" for image in request.images)
    last = sum(image.role == "last_frame" for image in request.images)
    references = sum(image.role == "reference_image" for image in request.images)
    if first > 1 or last > 1 or (last and not first):
        raise BusinessException("Vega Pro首尾帧各限1张，尾帧需要同时提供首帧", 400)
    if (first or last) and (references or request.videos or request.audios):
        raise BusinessException("Vega Pro首尾帧模式不能与普通图片、视频或音频参考混用", 400)
    if request.audios and not (request.images or request.videos):
        raise BusinessException("Vega Pro音频参考需要同时提供图片或视频", 400)
    if any(image.url.startswith("asset://") for image in request.images):
        raise BusinessException("Vega Pro不支持其他服务商的人像资产句柄", 400)
    ratio = request.ratio or ("adaptive" if request.images or request.videos else "16:9")
    if ratio == "adaptive" and not (request.images or request.videos):
        raise BusinessException("Vega Pro纯文生视频需要指定明确画幅比例", 400)
    return {"duration": duration, "resolution": resolution, "ratio": ratio}
