from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Header
from pydantic import BaseModel, ConfigDict, Field

from applications.hidata_aiend.src.controller.internal_auth import service_auth
from applications.shared.model_gateway import REDBEARHUB

if REDBEARHUB:
    from applications.hidata_aiend.src.provider.redbearhub import catalog as client, jobs
else:
    from applications.hidata_aiend.src.provider.hispeed import client, jobs
from applications.hidata_backend.shared.providers import hispeed
from applications.hidata_aiend.src.factory.audio_factory import audio_factory
from applications.hidata_aiend.src.schema.audio_schema import AudioGenerateRequest
from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_aiend.src.utils.provider_terminal import terminal_poll_rejection_code


class ProviderJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    family: Literal["image", "video", "audio", "text"]
    model: str = Field(min_length=1, max_length=200)
    action: Literal["submit", "poll", "check_config"]
    payload: dict[str, Any] = Field(default_factory=dict)
    provider_task_id: str = Field(default="", max_length=255)
    provider_state: dict[str, Any] = Field(default_factory=dict)


provider_job_router = APIRouter(prefix="/internal/provider-jobs", tags=["provider lifecycle"])


@provider_job_router.post("")
def run_provider_job(request: ProviderJobRequest, x_service_secret: str = Header(default="")):
    service_auth(x_service_secret)
    if hispeed.uses_hispeed_catalog():
        jobs.validate_route(request.model)
        if request.action == "check_config":
            client.check_configuration()
            return success_response(data={"configured": True})
        return success_response(data=asdict(jobs.run(request)))
    if request.family == "text":
        raise BusinessException("当前模型尚未适配持久异步任务", 422)
    factory = {"image": image_factory, "video": video_factory, "audio": audio_factory}[request.family]
    model = request.model
    if request.action != "submit" and request.provider_state.get("provider_code") in {"tencent_vod", "tencent_tokenhub"}:
        model = request.provider_state["provider_code"] + "/" + request.model.rsplit("/", 1)[-1]
    try:
        handler, context = factory.get_model(model)
    except RuntimeError as exc:
        raise BusinessException("生成模型环境变量未配置或模型路由不可用", 422 if request.action == "submit" else 503) from exc
    if request.action == "check_config":
        check = getattr(handler, "check_configuration", None)
        if callable(check):
            check()
        return success_response(data={"configured": True})
    if not callable(getattr(handler, "submit_job", None)) or not callable(getattr(handler, "poll_job", None)):
        raise BusinessException("当前模型尚未适配持久异步任务", 422)
    if request.action == "submit":
        schema = {"image": ImageGenerateRequest, "video": VideoGenerateRequest, "audio": AudioGenerateRequest}[request.family]
        payload = schema.model_validate({**request.payload, "model": request.model})
        job = handler.submit_job(payload, context)
    else:
        if not request.provider_task_id or any(char in request.provider_task_id for char in "/\\?#\r\n"):
            raise BusinessException("供应商任务标识无效", 422)
        try:
            job = handler.poll_job(request.provider_task_id, request.provider_state, context)
        except BusinessException as exc:
            code = terminal_poll_rejection_code(exc, request.provider_task_id)
            if code:
                exc.provider_error.setdefault("error_code", code)
                if code == "INVALID_PROVIDER_OUTPUT":
                    exc.provider_error["terminal_output_task_id"] = request.provider_task_id
            raise
    return success_response(data=asdict(job))
