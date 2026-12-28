from fastapi import APIRouter

from applications.hidata_aiend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_aiend.src.schema.image_schema import (
    ImageGenerateRequest,
    ImageGenerateResponse,
)
from applications.hidata_aiend.src.service.image_service import (
    image_service,
)

image_router = APIRouter(prefix="/hidata_aiend_image", tags=["hidata_aiend模块"])


@image_router.post(
    "/generate",
    response_model=(ResponseApi[ImageGenerateResponse]),
    summary="统一图片生成",
)
def generate_image(request: ImageGenerateRequest):
    """
    统一图片生成接口。

    根据请求中的模型编码，
    由ImageFactory自动选择：
    - 火山方舟
    - WaveSpeed
    - 其他已注册图片Provider
    """
    result = image_service.generate(request)

    return success_response(data=result)
