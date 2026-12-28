"""VOD request mapping; WAND versions follow the supplied vendor guide."""
import json

from applications.hidata_aiend.src.provider.tencent_tokenhub.tencent_image import TencentImage
from applications.hidata_aiend.src.provider.tencent_tokenhub.tencent_video import TencentVideo
from applications.hidata_aiend.src.provider.tencent_vod.jobs import VodJobs
from applications.hidata_aiend.src.provider.tencent_vod.vega_video import VEGA_VIDEO_MODELS, build_vega_params
from applications.hidata_aiend.src.utils.exception import BusinessException


def common_payload(request, context, models):
    pair = models.get(context.model_code)
    if pair is None:
        raise BusinessException("不支持的腾讯VOD模型", 400)
    # Keep model names and versions explicit; never infer a different model.
    name, version = context.model_id.split(":", 1)
    if (name, version) != pair:
        raise BusinessException("腾讯VOD模型配置与当前适配器不匹配", 424)
    options = request.provider_options
    if set(options) - {"storage_mode", "input_region", "revise"}:
        raise BusinessException("VOD仅支持storage_mode、input_region和revise扩展参数", 400)
    storage = options.get("storage_mode", "Temporary")
    region = options.get("input_region", "Mainland")
    if storage not in {"Temporary", "Permanent"} or region not in {"Mainland", "Oversea", "OverseaUSWest"}:
        raise BusinessException("VOD存储模式或输入区域无效", 400)
    payload = {"ModelName": name, "ModelVersion": version, "Prompt": request.prompt,
               "InputRegion": region, "OutputConfig": {
                   "StorageMode": storage, "LogoAdd": "Enabled" if request.watermark else "Disabled"}}
    if request.negative_prompt:
        payload["NegativePrompt"] = request.negative_prompt
    if request.seed is not None and request.seed >= 0:
        payload["Seed"] = request.seed
    if "revise" in options:
        if type(options["revise"]) is not bool:
            raise BusinessException("revise必须是布尔值", 400)
        payload["EnhancePrompt"] = "Enabled" if options["revise"] else "Disabled"
    return payload


class VodImage(VodJobs):
    kind = "image"
    MODELS = {
        "hy-image-3-0": ("Hunyuan", "3.0"),
        "hy-image-3-5-preview": ("Hunyuan", "3.5-preview"),
        "wand-vega-image-lite": ("wand-vega-image", "1.0-lite"),
        "wand-vega-image-flash": ("wand-vega-image", "1.0-flash"),
        "wand-vega-image-pro": ("wand-vega-image", "1.0-pro"),
    }

    @classmethod
    def build_payload(cls, request, context):
        payload = common_payload(request, context, cls.MODELS)
        output = payload["OutputConfig"]
        wand = context.model_code.startswith("wand-vega-image-")
        if request.guidance_scale is not None or request.quality not in {None, "auto"}:
            raise BusinessException("VOD图片不支持guidance_scale或quality", 400)
        if request.output_format not in {"png", "jpeg"}:
            raise BusinessException("VOD图片仅支持png/jpeg输出", 400)
        output["OutputFormat"] = request.output_format
        max_refs = 3 if context.model_code in {"hy-image-3-0", "wand-vega-image-lite"} else (6 if wand else 16)
        if len(request.images) > max_refs:
            raise BusinessException(f"当前VOD图片模型最多接受{max_refs}张参考图片", 400)
        if request.max_images != 1:
            if context.model_code not in {"wand-vega-image-flash", "wand-vega-image-pro"}:
                raise BusinessException("当前VOD图片模型每次仅支持生成一张图片", 400)
            output["OutputImageCount"] = request.max_images
        if request.images:
            payload["FileInfos"] = [{"Type": "Url", "Url": url} for url in request.images]
        if context.model_code == "hy-image-3-0":
            if len(request.prompt) > 8192:
                raise BusinessException("Hy-Image-3.0提示词不能超过8192字符", 400)
            size = TencentImage.resolve_size(request.size, request.ratio, "v3")
            if size:
                payload["ExtInfo"] = json.dumps({"AdditionalParameters": json.dumps({"size": size})})
        else:
            if request.ratio:
                output["AspectRatio"] = request.ratio
            if wand:
                # Live VOD validation rejects the guide's 1080P example:
                # OutputConfig.ImageSize must be one of 1K/2K/4K.
                if request.size not in {None, "1k", "2k", "4k"}:
                    raise BusinessException("WAND图片支持1k/2k/4k尺寸档位", 400)
                output["Resolution"] = (request.size or "1k").upper()
            elif request.size:
                if request.size not in {"1k", "2k", "4k"}:
                    raise BusinessException("VOD Hy-Image-3.5仅支持1k/2k/4k尺寸档位", 400)
                output["Resolution"] = request.size.upper()
        return payload


class VodVideo(VodJobs):
    kind = "video"
    MODELS = {
        **VEGA_VIDEO_MODELS,
        "tencent-minimax-h3": ("Hailuo", "H3"),
        "tencent-minimax-h3-max": ("Hailuo", "H3-Max"),
        "hy-video-1-5": ("Hunyuan", "1.5"),
    }

    @classmethod
    def build_payload(cls, request, context):
        payload = common_payload(request, context, cls.MODELS)
        # Reuse the existing model constraints, while keeping VOD's wire
        # representation separate from the preserved TokenHub adapter.
        vega = context.model_code in VEGA_VIDEO_MODELS
        checked = (build_vega_params(request, context) if vega else
                   TencentVideo.build_payload(request.model_copy(update={"provider_options": {}}), context))
        if any(image.url.startswith("asset://") for image in request.images):
            raise BusinessException("VOD不支持虚拟人像资产协议", 400)
        first = any(image.role == "first_frame" for image in request.images)
        if any(image.role == "last_frame" for image in request.images) and not first:
            raise BusinessException("VOD尾帧需要同时提供首帧", 400)
        files = [{"Type": "Url", "Url": image.url, "Category": "Image",
                  "Usage": {"first_frame": "FirstFrame", "last_frame": "LastFrame",
                            "reference_image": "Reference"}[image.role]} for image in request.images]
        files += [{"Type": "Url", "Url": url, "Category": "Video", "Usage": "Reference"} for url in request.videos]
        files += [{"Type": "Url", "Url": url, "Category": "Audio", "Usage": "Reference"} for url in request.audios]
        if files:
            payload["FileInfos"] = files
        output = payload["OutputConfig"]
        output["Duration"] = checked["duration"]
        output["Resolution"] = checked["resolution"].upper()
        if vega and request.generate_audio is not None:
            output["AudioGeneration"] = "Enabled" if request.generate_audio else "Disabled"
        ratio = checked.get("ratio") or checked.get("aspect_ratio")
        if ratio and ratio != "adaptive":
            output["AspectRatio"] = ratio
        return payload


vod_image = VodImage()
vod_video = VodVideo()
