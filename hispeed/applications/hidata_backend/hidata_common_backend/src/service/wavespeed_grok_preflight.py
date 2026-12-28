"""Reject unsupported WaveSpeed Grok options before quoting or freezing points."""

from applications.hidata_backend.hidata_common_backend.src.config.model_capabilities import (
    get_model_capabilities,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def validate_wavespeed_grok_request(model_code, params, inputs):
    if model_code not in {"ws-grok-image", "ws-grok-image-quality", "ws-grok-video"}:
        return
    capabilities = get_model_capabilities(model_code)
    for field, option in (
        ("size", "resolutions"),
        ("resolution", "resolutions"),
        ("duration", "durations"),
    ):
        if params.get(field) is not None:
            value = params[field]
            if field == "duration" and isinstance(value, str) and value.isdigit():
                value = int(value)
            if field not in capabilities["parameters"] or value not in (
                capabilities[option] or []
            ):
                raise BusinessException(f"WaveSpeed Grok不支持所选{field}", 400)
    if (
        params.get("provider_options")
        or any(
            params.get(k) is not None
            for k in (
                "negative_prompt",
                "seed",
                "guidance_scale",
                "quality",
                "fps",
                "generate_audio",
                "return_last_frame",
            )
        )
        or params.get("watermark")
    ):
        raise BusinessException("WaveSpeed Grok不支持所选高级参数", 400)
    if model_code != "ws-grok-video":
        count = params.get("max_images", 1)
        maximum = 4 if model_code == "ws-grok-image-quality" else 1
        if type(count) is not int or not 1 <= count <= maximum:
            raise BusinessException("WaveSpeed Grok生成图片数量超出限制", 400)
    else:
        roles = [item.get("role") for item in inputs]
        if "last_frame" in roles or ("first_frame" in roles and len(inputs) != 1):
            raise BusinessException("WaveSpeed Grok不支持尾帧或首帧混用", 400)
