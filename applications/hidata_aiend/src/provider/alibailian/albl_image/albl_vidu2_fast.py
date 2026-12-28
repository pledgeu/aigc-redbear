from typing import Any, ClassVar

from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


class AlblVidu2Fast:
    """阿里百炼Vidu Q2 Fast参考生图请求构造器。"""

    model_code = "vidu2-fast"
    async_task = True
    SUPPORTED_SIZES: ClassVar[set[str]] = {
        "768*1376",
        "848*1264",
        "896*1200",
        "928*1152",
        "1024*1024",
        "1152*928",
        "1200*896",
        "1264*848",
        "1376*768",
        "1584*672",
    }

    @classmethod
    def build_params(
        cls,
        request: ImageGenerateRequest,
        context: ProviderContext,
    ) -> dict[str, Any]:
        cls._validate_request(request)
        content = [{"text": request.prompt}]
        content.extend({"image": image_url} for image_url in request.images)
        parameters: dict[str, Any] = {
            "n": 1,
            "watermark": request.watermark,
        }
        if request.size is not None:
            parameters["size"] = request.size.replace("x", "*")
        if request.seed is not None and request.seed >= 0:
            parameters["seed"] = request.seed
        return {
            "model": context.model_id,
            "input": {"messages": [{"role": "user", "content": content}]},
            "parameters": parameters,
        }

    @classmethod
    def _validate_request(cls, request: ImageGenerateRequest) -> None:
        if request.provider_options:
            raise BusinessException("Vidu Q2 Fast不支持额外Provider参数", 400)
        if len(request.prompt) > 5000:
            raise BusinessException("Vidu Q2 Fast提示词不能超过5000个字符", 400)
        if len(request.images) > 14:
            raise BusinessException("Vidu Q2 Fast最多支持14张参考图片", 400)
        if request.max_images != 1:
            raise BusinessException("Vidu Q2 Fast固定生成1张图片", 400)
        if request.negative_prompt is not None:
            raise BusinessException("Vidu Q2 Fast不支持negative_prompt", 400)
        if request.ratio is not None:
            raise BusinessException("Vidu Q2 Fast请通过size设置输出尺寸", 400)
        if request.output_format != "png":
            raise BusinessException("Vidu Q2 Fast只返回PNG图片", 400)
        if request.quality is not None or request.guidance_scale is not None:
            raise BusinessException(
                "Vidu Q2 Fast不支持quality或guidance_scale参数", 400
            )
        if request.size is not None:
            normalized_size = request.size.replace("x", "*")
            if normalized_size not in cls.SUPPORTED_SIZES:
                raise BusinessException("Vidu Q2 Fast不支持该输出尺寸", 400)
