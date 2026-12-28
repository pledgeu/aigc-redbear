from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblZImageTurbo:
    """阿里百炼Z-Image Turbo文生图请求构造器。"""

    model_code = "z-image-turbo"
    async_task = False
    submit_path = "/services/aigc/multimodal-generation/generation"
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {"prompt_extend"}

    @classmethod
    def build_params(
        cls,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        parameters: dict[str, Any] = {
            "prompt_extend": options.get("prompt_extend", False),
        }
        if request.size is not None:
            parameters["size"] = request.size.replace("x", "*")
        if request.seed is not None and request.seed >= 0:
            parameters["seed"] = request.seed
        return {
            "model": context.model_id,
            "input": {
                "messages": [
                    {
                        "role": "user",
                        "content": [{"text": request.prompt}],
                    }
                ]
            },
            "parameters": parameters,
        }

    @classmethod
    def _validate_request(cls, request: ImageGenerateRequest) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            raise BusinessException(
                "阿里百炼Z-Image Turbo不支持以下Provider参数："
                + ", ".join(sorted(unsupported)),
                400,
            )
        if len(request.prompt) > 800:
            raise BusinessException("Z-Image Turbo提示词不能超过800个字符", 400)
        if request.images:
            raise BusinessException("Z-Image Turbo仅支持文生图，不能传入参考图片", 400)
        if request.max_images != 1:
            raise BusinessException("Z-Image Turbo固定生成1张图片", 400)
        if request.negative_prompt is not None:
            raise BusinessException("Z-Image Turbo不支持negative_prompt", 400)
        if request.ratio is not None:
            raise BusinessException("Z-Image Turbo请通过size设置输出尺寸", 400)
        if request.output_format != "png":
            raise BusinessException("Z-Image Turbo只返回PNG图片", 400)
        if request.quality is not None or request.guidance_scale is not None:
            raise BusinessException(
                "Z-Image Turbo不支持quality或guidance_scale参数", 400
            )
        if request.watermark:
            raise BusinessException("Z-Image Turbo不支持watermark参数", 400)
        if request.size is not None:
            cls._validate_size(request.size)

        prompt_extend = options.get("prompt_extend")
        if prompt_extend is not None and not isinstance(prompt_extend, bool):
            raise BusinessException("prompt_extend必须是布尔值", 400)
        return options

    @staticmethod
    def _validate_size(size: str) -> None:
        normalized = size.replace("x", "*")
        parts = normalized.split("*")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            raise BusinessException("size格式必须为宽x高或宽*高", 400)
        width, height = (int(part) for part in parts)
        if not 512 * 512 <= width * height <= 2048 * 2048:
            raise BusinessException(
                "Z-Image Turbo输出总像素必须在512*512到2048*2048之间",
                400,
            )
