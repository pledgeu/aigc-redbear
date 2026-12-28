"""Grok Imagine on WaveSpeed, with separate generation and editing endpoints."""

from dataclasses import replace

from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_image import WsImage
from applications.hidata_aiend.src.utils.exception import BusinessException


class WsGrokImagineImage(WsImage):
    MODEL_CODES = frozenset({"ws-grok-image", "ws-grok-image-quality"})
    STANDARD_RATIOS = {
        "2:1",
        "20:9",
        "16:9",
        "4:3",
        "3:2",
        "1:1",
        "2:3",
        "3:4",
        "9:16",
        "9:20",
        "1:2",
    }
    QUALITY_RATIOS = {"1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3"}

    @classmethod
    def _build_request_params(cls, request, context):
        if context.model_code.startswith("ws-grok-image-2-0"):
            editing = context.model_code.endswith("-edit")
            if (bool(request.images) != editing or len(request.images) > 3 or request.max_images != 1 or request.quality not in {None, "medium", "low"}
                    or request.size not in {None, "1k", "2k"} or request.ratio not in cls.QUALITY_RATIOS | {None}
                    or request.provider_options or request.watermark or request.negative_prompt
                    or request.seed is not None or request.guidance_scale is not None):
                raise BusinessException("Grok Image 2.0 文生图参数无效", 400)
            mode_params = {"images": request.images} if editing else {"aspect_ratio": request.ratio or "1:1"}
            return {"prompt": request.prompt, **mode_params,
                    "resolution": request.size or "1k", "quality": request.quality or "low"}
        if context.model_code not in cls.MODEL_CODES:
            raise BusinessException("未注册的WaveSpeed Grok图片模型", 400)
        quality = context.model_code == "ws-grok-image-quality"
        if (
            request.provider_options
            or any(
                getattr(request, field) is not None
                for field in ("negative_prompt", "seed", "guidance_scale", "quality")
            )
            or request.watermark
        ):
            raise BusinessException("WaveSpeed Grok图片不支持所选高级参数", 400)
        if len(request.images) > (3 if quality else 1):
            raise BusinessException("WaveSpeed Grok参考图片数量超出限制", 400)
        if request.max_images > (4 if quality else 1):
            raise BusinessException("WaveSpeed Grok生成图片数量超出限制", 400)

        params = {"prompt": request.prompt}
        if quality:
            if request.size not in {None, "1k", "2k"}:
                raise BusinessException("Grok Image Quality仅支持1k/2k", 400)
            params.update(
                resolution=request.size or "1k",
                num_images=request.max_images,
                output_format=request.output_format,
                enable_base64_output=False,
            )
            ratios = cls.QUALITY_RATIOS | (
                {"auto", "adaptive"} if request.images else set()
            )
            if request.ratio is not None and request.ratio not in ratios:
                raise BusinessException("Grok Image Quality不支持所选比例", 400)
            params["aspect_ratio"] = (
                "auto"
                if request.ratio == "adaptive"
                else (request.ratio or ("auto" if request.images else "1:1"))
            )
            if request.images:
                params["images"] = request.images
        else:
            if request.size is not None:
                raise BusinessException("WaveSpeed Grok Image不支持指定分辨率", 400)
            if request.images:
                if request.ratio is not None:
                    raise BusinessException("Grok Image编辑沿用原图比例", 400)
                params["image"] = request.images[0]
            else:
                if request.output_format not in {"png", "jpeg"}:
                    raise BusinessException("Grok Image仅支持png/jpeg", 400)
                if (
                    request.ratio is not None
                    and request.ratio not in cls.STANDARD_RATIOS
                ):
                    raise BusinessException("Grok Image不支持所选比例", 400)
                params.update(
                    aspect_ratio=request.ratio or "1:1",
                    output_format=request.output_format,
                )
        return params

    @staticmethod
    def _route(request, context):
        # The configured ID is the family root; only documented modes are appended.
        return replace(
            context,
            model_id=context.model_id.rstrip("/")
            + ("/edit" if request.images else "/text-to-image"),
        )

    def submit_job(self, request, context):
        return super().submit_job(request, self._route(request, context))

    def generate(self, request, context):
        return super().generate(request, self._route(request, context))


ws_grok_image = WsGrokImagineImage()
