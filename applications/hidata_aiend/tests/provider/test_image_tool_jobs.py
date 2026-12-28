from dataclasses import asdict
import pytest

from applications.hidata_aiend.src.provider.wavespeed.ws_image.image_tools import (
    IMAGE_TOOL_MODELS,
)
from applications.hidata_aiend.src.provider.wavespeed.ws_image.ws_image import WsImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.mark.parametrize("code", IMAGE_TOOL_MODELS)
def test_dedicated_tools_submit_real_provider_payload_and_preserve_id(
    monkeypatch, code
):
    context = ProviderContext(
        provider_code="wavespeed", model_code=code, model_id=IMAGE_TOOL_MODELS[code]
    )
    images = ["https://media.example/source.png"]
    if code == "ws-image-erase":
        images.append("https://media.example/mask.png")
    request = ImageGenerateRequest(
        model=code, prompt="edit only selected region", images=images
    )
    if code == "ws-image-upscale":
        from io import BytesIO
        from PIL import Image
        data = BytesIO()
        Image.new("RGB", (120, 80)).save(data, format="PNG")
        monkeypatch.setattr("applications.hidata_backend.shared.media.subtitle_mask_service.download_public_media", lambda *args, **kwargs: data.getvalue())
    calls = []
    handler = WsImage()

    def transport(method, path, **kwargs):
        calls.append((method, path, kwargs))
        return {"data": {"id": "job", "status": "created"}}

    monkeypatch.setattr(handler.client, "request", transport)
    response = asdict(handler.submit_job(request, context))
    assert response["provider_task_id"] == "job"
    assert calls[0][1] == IMAGE_TOOL_MODELS[code]
    assert calls[0][2]["json"]["enable_base64_output"] is False
    if code == "ws-image-upscale":
        assert calls[0][2]["json"]["target_resolution"] == "4k"
        assert response["provider_state"]["source_dimensions"] == [120, 80]
    if code == "ws-image-erase":
        assert calls[0][2]["json"]["mask_image"] == images[1]
    if code == "ws-image-layered":
        assert calls[0][2]["json"]["num_layers"] == 4


def test_erase_without_mask_never_posts(monkeypatch):
    handler = WsImage()
    monkeypatch.setattr(
        handler.client, "request", lambda *args, **kwargs: pytest.fail("paid POST")
    )
    with pytest.raises(BusinessException):
        handler.submit_job(
            ImageGenerateRequest(
                model="ws-image-erase",
                prompt="erase",
                images=["https://media.example/source.png"],
            ),
            ProviderContext(
                provider_code="wavespeed",
                model_code="ws-image-erase",
                model_id=IMAGE_TOOL_MODELS["ws-image-erase"],
            ),
        )


def test_configured_standard_generator_cannot_impersonate_exact_tool():
    with pytest.raises(BusinessException):
        WsImage._build_request_params(
            ImageGenerateRequest(
                model="ws-image-erase",
                prompt="erase",
                images=[
                    "https://media.example/source.png",
                    "https://media.example/mask.png",
                ],
            ),
            ProviderContext(
                provider_code="wavespeed",
                model_code="ws-image-erase",
                model_id="openai/gpt-image-2/edit",
            ),
        )


def test_layers_reject_boolean_counts_and_unsupported_parameters():
    for options in [{"num_layers": True}, {"num_layers": 9}, {"arbitrary": 1}]:
        with pytest.raises(BusinessException):
            WsImage._build_request_params(
                ImageGenerateRequest(
                    model="ws-image-layered",
                    prompt="layers",
                    images=["https://media.example/source.png"],
                    provider_options=options,
                ),
                ProviderContext(
                    provider_code="wavespeed",
                    model_code="ws-image-layered",
                    model_id=IMAGE_TOOL_MODELS["ws-image-layered"],
                ),
            )
