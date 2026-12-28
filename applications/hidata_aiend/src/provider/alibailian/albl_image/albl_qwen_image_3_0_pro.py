from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblQwenImage30Pro:
    """阿里百炼Qwen Image 3.0 Pro请求构造器。"""

    model_code = "qwen-image-3-0-pro"
    PROVIDER_OPTION_KEYS: ClassVar[set[str]] = {
        "prompt_extend",
        "prompt_extend_mode",
    }
    PROMPT_EXTEND_MODES: ClassVar[set[str]] = {"direct", "agent"}

    @classmethod
    def build_params(
        cls,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        options = cls._validate_request(request)
        content = [{"image": image_url} for image_url in request.images]
        content.append({"text": request.prompt})

        parameters: dict[str, Any] = {
            "n": request.max_images,
            "watermark": request.watermark,
        }
        if request.size is not None:
            parameters["size"] = request.size.replace("x", "*")
        if request.negative_prompt is not None:
            parameters["negative_prompt"] = request.negative_prompt
        if request.seed is not None and request.seed >= 0:
            parameters["seed"] = request.seed

        parameters["prompt_extend"] = options.get("prompt_extend", True)
        prompt_extend_mode = options.get("prompt_extend_mode")
        if prompt_extend_mode is not None:
            parameters["prompt_extend_mode"] = prompt_extend_mode
        return {
            "model": context.model_id,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": parameters,
        }

    @classmethod
    def _validate_request(cls, request: ImageGenerateRequest) -> dict[str, Any]:
        options = dict(request.provider_options or {})
        unsupported = set(options) - cls.PROVIDER_OPTION_KEYS
        if unsupported:
            raise BusinessException(
                "阿里百炼Qwen Image 3.0 Pro不支持以下Provider参数："
                + ", ".join(sorted(unsupported)),
                400,
            )
        if len(request.images) > 3:
            raise BusinessException("Qwen Image 3.0 Pro最多支持3张参考图片", 400)
        if request.max_images > 6:
            raise BusinessException("Qwen Image 3.0 Pro最多生成6张图片", 400)
        if request.ratio is not None:
            raise BusinessException("Qwen Image 3.0 Pro请通过size设置输出尺寸", 400)
        if request.output_format != "png":
            raise BusinessException("Qwen Image 3.0 Pro只返回PNG图片", 400)
        if request.quality is not None or request.guidance_scale is not None:
            raise BusinessException(
                "Qwen Image 3.0 Pro不支持quality或guidance_scale参数", 400
            )
        if request.size is not None:
            cls._validate_size(request.size)

        prompt_extend = options.get("prompt_extend")
        if prompt_extend is not None and not isinstance(prompt_extend, bool):
            raise BusinessException("prompt_extend必须是布尔值", 400)
        prompt_extend_mode = options.get("prompt_extend_mode")
        if prompt_extend_mode is not None:
            if not isinstance(prompt_extend_mode, str):
                raise BusinessException("prompt_extend_mode必须是字符串", 400)
            prompt_extend_mode = prompt_extend_mode.strip().lower()
            if prompt_extend_mode not in cls.PROMPT_EXTEND_MODES:
                raise BusinessException("prompt_extend_mode只支持direct或agent", 400)
            if request.images and prompt_extend_mode == "agent":
                raise BusinessException(
                    "图生图模式的prompt_extend_mode不能使用agent", 400
                )
            options["prompt_extend_mode"] = prompt_extend_mode
        return options

    @staticmethod
    def _validate_size(size: str) -> None:
        normalized = size.replace("x", "*")
        parts = normalized.split("*")
        if len(parts) != 2 or not all(part.isdigit() for part in parts):
            raise BusinessException("size格式必须为宽x高或宽*高", 400)
        width, height = (int(part) for part in parts)
        pixel_count = width * height
        if not 512 * 512 <= pixel_count <= 2048 * 2048:
            raise BusinessException(
                "Qwen Image 3.0 Pro输出总像素必须在512*512到2048*2048之间",
                400,
            )
        ratio = width / height
        if not 1 / 8 <= ratio <= 8:
            raise BusinessException(
                "Qwen Image 3.0 Pro输出宽高比必须在1:8到8:1之间", 400
            )
