import hmac
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from applications.hidata_aiend.src.factory.audio_factory import audio_factory
from applications.hidata_aiend.src.schema.audio_schema import AudioGenerateRequest
from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


class ProviderJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    family: Literal["image", "video", "audio"]
    model: str = Field(min_length=1, max_length=200)
    action: Literal["submit", "poll"]
    payload: dict[str, Any] = Field(default_factory=dict)
    provider_task_id: str = Field(default="", max_length=255)
    provider_state: dict[str, Any] = Field(default_factory=dict)


provider_job_router = APIRouter(prefix="/internal/provider-jobs", tags=["provider lifecycle"])


@provider_job_router.post("")
def run_provider_job(request: ProviderJobRequest, x_service_secret: str = Header(default="")):
    from applications.hidata_aiend.src.config.env import get_env

    expected = get_env("AIEND_INTERNAL_SERVICE_SECRET", "")
    if not expected or not hmac.compare_digest(expected, x_service_secret):
        raise BusinessException("内部服务认证失败", 403)
    factory = {"image": image_factory, "video": video_factory, "audio": audio_factory}[request.family]
    model = request.model
    if request.action != "submit" and request.provider_state.get("provider_code") in {"tencent_vod", "tencent_tokenhub"}:
        model = request.provider_state["provider_code"] + "/" + request.model.rsplit("/", 1)[-1]
    handler, context = factory.get_model(model)
    if not callable(getattr(handler, "submit_job", None)) or not callable(getattr(handler, "poll_job", None)):
        raise BusinessException("当前模型尚未适配持久异步任务", 422, submission_rejected=request.action == "submit")
    if request.action == "submit":
        schema = {"image": ImageGenerateRequest, "video": VideoGenerateRequest, "audio": AudioGenerateRequest}[request.family]
        try:
            payload = schema.model_validate({**request.payload, "model": request.model})
        except ValidationError:
            raise BusinessException("生成任务参数校验失败", 422, submission_rejected=True) from None
        job = handler.submit_job(payload, context)
    else:
        if not request.provider_task_id or any(char in request.provider_task_id for char in "/\\?#\r\n"):
            raise BusinessException("供应商任务标识无效", 422)
        job = handler.poll_job(request.provider_task_id, request.provider_state, context)
    return success_response(data=asdict(job))
