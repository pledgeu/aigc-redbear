from fastapi import APIRouter

from applications.hidata_aiend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_aiend.src.schema.text_schema import (
    TextGenerateRequest,
    TextGenerateResponse,
)
from applications.hidata_aiend.src.service.text_service import text_service

text_router = APIRouter(tags=["hidata_aiend模块"], prefix="/hidata_aiend_text")


@text_router.post(
    "/generate",
    response_model=ResponseApi[TextGenerateResponse],
    summary="统一文本生成",
)
def generate_text(request: TextGenerateRequest):
    """
    统一文本生成接口。

    根据 request.model 自动选择对应供应商和真实模型。
    """
    result = text_service.generate(request)

    return success_response(data=result)
