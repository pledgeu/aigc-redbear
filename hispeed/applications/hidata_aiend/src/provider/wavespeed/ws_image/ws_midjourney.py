import io
from typing import Any

from PIL import Image, UnidentifiedImageError

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media


def prepare_style_reference(params: dict[str, Any], client: Any) -> dict[str, Any]:
    """Upload the checked bytes before paid inference; signed OSS sref URLs fail upstream."""
    content = download_public_media(params["sref"], max_bytes=20 * 1024 * 1024,
                                    timeout_seconds=20, label="Midjourney风格参考图")
    try:
        with Image.open(io.BytesIO(content)) as image:
            extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(image.format)
            if not extension or image.width * image.height > 64_000_000:
                raise BusinessException("Midjourney风格参考图需要不超过6400万像素的PNG、JPEG或WebP图片", 400)
            image.verify()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise BusinessException("Midjourney风格参考图无法读取，请重新上传", 400) from exc
    stream = io.BytesIO(content)
    stream.name = "midjourney-style." + extension
    try:
        url = client.upload(stream, timeout=30)
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError("Invalid uploaded reference URL")
    except Exception as exc:
        raise BusinessException("Midjourney风格参考图传输失败，尚未提交生成任务，请稍后重试", 503,
                                provider_error={"phase": "preflight", "terminal": False}) from exc
    return {**params, "sref": url}


class WsMidjourneyT2I:
    """One Midjourney v8.1 request returns four images; sref is style only."""

    model_code = "midjourney-text-to-image"
    STYLE_REFERENCE = False
    RATIOS = {"1:1", "9:16", "16:9", "4:3", "3:4", "2:3", "3:2", "9:21", "21:9"}
    OPTION_KEYS = {"hd", "quality", "stylize", "chaos", "weird"}

    @classmethod
    def build_params(cls, request: ImageGenerateRequest, context: ProviderContext) -> dict[str, Any]:
        if len(request.images or []) != int(cls.STYLE_REFERENCE):
            raise BusinessException("Midjourney风格参考需要且仅支持1张图片" if cls.STYLE_REFERENCE else "Midjourney文生图不接受参考图片", 400)
        if request.ratio is not None and request.ratio not in cls.RATIOS:
            raise BusinessException(f"Midjourney不支持比例{request.ratio}", 400)
        for field in ("size", "quality", "negative_prompt", "guidance_scale"):
            if getattr(request, field) is not None:
                raise BusinessException(f"Midjourney不支持{field}参数", 400)
        if request.output_format != "png":
            raise BusinessException("Midjourney仅提供PNG输出", 400)
        if request.watermark or request.max_images != 1:
            raise BusinessException("Midjourney每次固定生成一组4张图片，不支持水印", 400)
        options = dict(request.provider_options or {})
        if set(options) - cls.OPTION_KEYS:
            raise BusinessException("Midjourney存在不支持的Provider参数", 400)
        if "hd" in options and not isinstance(options["hd"], bool):
            raise BusinessException("hd必须是布尔值", 400)
        for field, maximum in (("stylize", 1000), ("chaos", 100), ("weird", 3000)):
            if field in options and (type(options[field]) is not int or not 0 <= options[field] <= maximum):
                raise BusinessException(f"{field}必须是0至{maximum}的整数", 400)
        if "quality" in options and (type(options["quality"]) is not int or options["quality"] not in (1, 4)):
            raise BusinessException("quality必须是1或4", 400)
        params = {"prompt": request.prompt, "aspect_ratio": request.ratio or "1:1",
                  "hd": False, "quality": 1, "stylize": 0, "chaos": 0, "weird": 0, "seed": -1, **options}
        if request.seed is not None:
            params["seed"] = request.seed
        if cls.STYLE_REFERENCE:
            params["sref"] = request.images[0]
        return params


class WsMidjourneyStyle(WsMidjourneyT2I):
    model_code = "midjourney-image-edit"
    STYLE_REFERENCE = True
