"""Dedicated image utility payloads; never substitute a normal image prompt."""

from applications.hidata_aiend.src.utils.exception import BusinessException

IMAGE_TOOL_MODELS = {
    "ws-image-upscale": "wavespeed-ai/image-upscaler",
    "ws-image-upscale-crisp": "recraft-ai/recraft-crisp-upscale",
    "ws-image-edit-qwen": "wavespeed-ai/qwen-image/edit",
    "ws-image-erase": "wavespeed-ai/image-eraser",
    "ws-image-outpaint": "wavespeed-ai/image-zoom-out",
    "ws-image-layered": "wavespeed-ai/qwen-image/layered",
    "ws-image-remove-background": "wavespeed-ai/image-background-remover",
}


def build_image_tool_params(request, context):
    expected = IMAGE_TOOL_MODELS[context.model_code]
    if context.model_id != expected:
        raise BusinessException("图片专用模型配置不匹配，拒绝替换为普通生图模型", 422)
    count = 2 if context.model_code == "ws-image-erase" else 1
    if len(request.images) != count:
        raise BusinessException("擦除需原图和蒙版，其他图片工具需一张原图", 422)
    if any(
        getattr(request, key) is not None
        for key in ("size", "ratio", "quality", "negative_prompt", "seed")
    ):
        raise BusinessException("当前专用工具不支持尺寸、比例或质量覆盖", 422)
    options = request.provider_options or {}
    if set(options) - {"num_layers"}:
        raise BusinessException("图片专用工具参数未受支持", 422)
    if context.model_code == "ws-image-upscale":
        import base64
        from applications.hidata_backend.shared.media.subtitle_mask_service import download_public_media
        from applications.hidata_aiend.src.service.image_upscale import prepare_upscale
        raw = download_public_media(request.images[0], max_bytes=40 * 1024 * 1024, timeout_seconds=30, label="超分原图")
        payload, _ = prepare_upscale("data:image/png;base64," + base64.b64encode(raw).decode())
        payload["enable_base64_output"] = False
        return payload
    payload = {"image": request.images[0], "enable_base64_output": False}
    if context.model_code == "ws-image-edit-qwen":
        payload.update(prompt=request.prompt, output_format="png")
    elif context.model_code == "ws-image-erase":
        payload.update(mask_image=request.images[1], output_format="png")
    elif context.model_code == "ws-image-outpaint":
        payload["output_format"] = "png"
    elif context.model_code == "ws-image-layered":
        count = options.get("num_layers", 4)
        if type(count) is not int or not 2 <= count <= 8:
            raise BusinessException("图层数量须为2至8", 422)
        payload["num_layers"] = count
        if request.prompt.strip():
            payload["prompt"] = request.prompt
    if context.model_code != "ws-image-layered" and options:
        raise BusinessException("仅分层模型支持图层数量", 422)
    return payload
