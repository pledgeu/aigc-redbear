"""Private, side-effect free discovery of supported generation routes for publications."""
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from applications.hidata_aiend.src.config.env import get_env
from applications.hidata_aiend.src.controller.open_image_controller import service_auth
from applications.hidata_aiend.src.factory.audio_factory import audio_factory
from applications.hidata_aiend.src.factory.image_factory import image_factory
from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.schema.common_schema import success_response
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers import token6688, token6688_audio, token6688_video

router = APIRouter(prefix="/internal/model-readiness", dependencies=[Depends(service_auth)], include_in_schema=False)
FACTORIES = {"audio": audio_factory, "image": image_factory, "video": video_factory}
T2I, I2I, T2A, T2V, I2V = "text_to_image", "image_to_image", "text_to_audio", "text_to_video", "image_to_video"


class ModelReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(pattern=r"^[a-z0-9_-]{1,64}$")
    model: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,120}$")
    modality: Literal["image", "audio", "video"]


class ReadinessRequest(BaseModel):
    models: list[ModelReference] = Field(max_length=256)


def _supported(ref):
    """Explicitly supported operations for the public file and parameter schema."""
    code = ref.model
    if ref.modality == "audio":
        if ref.provider == "huoshanfangzhou" and code == "doubao-seed-tts-2-0":
            return {T2A}, ("HUOSHANFANGZHOU_VOICE_API_KEY", "HUOSHANFANGZHOU_API_KEY", "HUOSHANFANGZHOU_ENDPOINT")
        if ref.provider == "token6688_audio" and code == token6688_audio.MODEL:
            return {T2A}, ("TOKEN6688_AUDIO_API_KEY",)
    if ref.modality == "video":
        if ref.provider == "dreamkey" and code == "dreamkey-seedance-2-5":
            from applications.hidata_aiend.src.provider.osprey.seedance25 import KEY, preferred
            if preferred():
                return {T2V}, (KEY,)
            return {T2V}, ("DREAMKEY_API_KEY",)
        if ref.provider == "token6688_video" and code in token6688_video.MODELS:
            modes = set(token6688_video.capabilities(code)["modes"])
            tasks = modes & {T2V, I2V}
            if "reference_to_video" in modes:
                tasks.add(I2V)
            return tasks, ("TOKEN6688_VIDEO_API_KEY",)
        if ref.provider == "token6688" and code in token6688.MODELS:
            return {T2V, I2V}, ("TOKEN6688_API_KEY",)
        if ref.provider == "huoshanfangzhou" and code.startswith("doubao-seedance-"):
            return {T2V, I2V}, ("HUOSHANFANGZHOU_API_KEY", "HUOSHANFANGZHOU_ENDPOINT")
        if ref.provider == "alibailian" and code.startswith("vidu-q3-"):
            if code.endswith("-t2v"):
                return {T2V}, ("ALIBAILIAN_API_KEY", "ALIBAILIAN_ENDPOINT")
            if code.endswith("-i2v"):
                return {I2V}, ("ALIBAILIAN_API_KEY", "ALIBAILIAN_ENDPOINT")
        if ref.provider == "wavespeed":
            if code in {"ws-grok-video", "ws-grok-video-1-5"}:
                return {T2V, I2V}, ("WAVESPEED_API_KEY", "WAVESPEED_ENDPOINT")
            if code in {"ws-grok-video-reference", "ws-grok-video-1-5-reference"}:
                return {I2V}, ("WAVESPEED_API_KEY", "WAVESPEED_ENDPOINT")
    if ref.modality == "image":
        if ref.provider == "huoshanfangzhou" and code in {
            "doubao-seedream-5-5", "doubao-seedream-5-0-pro", "doubao-seedream-5-0-lite",
        }:
            return {T2I, I2I}, ("HUOSHANFANGZHOU_API_KEY", "HUOSHANFANGZHOU_ENDPOINT")
        if ref.provider == "wavespeed":
            if code in {"ws-grok-image", "ws-grok-image-quality"}:
                return {T2I, I2I}, ("WAVESPEED_API_KEY", "WAVESPEED_ENDPOINT")
            if code == "ws-grok-image-2-0":
                return {T2I}, ("WAVESPEED_API_KEY", "WAVESPEED_ENDPOINT")
            if code == "ws-grok-image-2-0-edit":
                return {I2I}, ("WAVESPEED_API_KEY", "WAVESPEED_ENDPOINT")
    return set(), ()


def describe(ref):
    modes, keys = _supported(ref)
    if not modes or not all((get_env(key) or "").strip() for key in keys):
        return []
    try:
        handler, context = FACTORIES[ref.modality].get_model(f"{ref.provider}/{ref.model}")
        if context.model_code != ref.model or context.provider_code != ref.provider:
            return []
        if ref.provider == "huoshanfangzhou" and ref.modality in {"audio", "video"}:
            if context.model_code not in handler.MODEL_HANDLERS:
                return []
        if ref.provider == "alibailian" and context.model_code not in handler.HTTP_BUILDERS:
            return []
        if ref.modality == "video" or ref.provider in {"token6688_audio", "wavespeed"}:
            if not all(callable(getattr(handler, name, None)) for name in ("submit_job", "poll_job")):
                return []
        return sorted(modes)
    except (AttributeError, BusinessException, ImportError, RuntimeError, ValueError):
        # Missing model ID, SDK or handler. Never echo configuration to the caller.
        return []


@router.post("")
def describe_models(request: ReadinessRequest):
    rows = []
    for ref in request.models:
        tasks = describe(ref)
        if tasks:
            rows.append({**ref.model_dump(), "task_types": tasks})
    return success_response(data={"items": rows})
