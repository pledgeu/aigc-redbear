from fastapi import (
    APIRouter,
)

from applications.hidata_aiend.src.schema.audio_schema import (
    AudioGenerateRequest,
    AudioGenerateResponse,
)
from applications.hidata_aiend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_aiend.src.service.audio_service import (
    audio_service,
)

audio_router = APIRouter(prefix="/hidata_aiend_audio", tags=["hidata_aiend模块"])


@audio_router.post(
    "/generate",
    response_model=(ResponseApi[AudioGenerateResponse]),
    summary="统一音频生成",
)
def generate_audio(request: AudioGenerateRequest):
    """
    统一音频生成接口。

    根据请求中的模型编码，
    由AudioFactory自动选择：
    - 火山方舟
    - 其他已注册音频Provider
    """
    result = audio_service.generate(request)

    return success_response(data=result)
