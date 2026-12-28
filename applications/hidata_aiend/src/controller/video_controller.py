from fastapi import APIRouter

from applications.hidata_aiend.src.schema.common_schema import (
    ResponseApi,
    success_response,
)
from applications.hidata_aiend.src.schema.video_schema import (
    VideoGenerateRequest,
    VideoGenerateResponse,
)
from applications.hidata_aiend.src.service.video_service import (
    video_service,
)

video_router = APIRouter(prefix="/hidata_aiend_video", tags=["hidata_aiend模块"])


@video_router.post(
    "/generate",
    response_model=(ResponseApi[VideoGenerateResponse]),
    summary="统一视频生成",
)
def generate_video(request: VideoGenerateRequest):
    """
    统一视频生成接口。

    根据请求中的模型编码，
    由VideoFactory自动选择：
    - 火山方舟
    - WaveSpeed
    - 阿里百炼（HappyHorse 模型）
    - 移动云MOMA
    - 其他已注册视频Provider
    """
    result = video_service.generate(request)

    return success_response(data=result)
