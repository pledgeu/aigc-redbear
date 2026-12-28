from __future__ import annotations

import pytest

from applications.hidata_aiend.src.config.settings import settings
from applications.hidata_aiend.src.factory.video_factory import VideoFactory
from applications.hidata_aiend.src.provider.osprey.osprey_client import osprey_client
from applications.hidata_aiend.src.provider.osprey.osprey_video import OspreyH3, OspreyVideo
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest


def context() -> ProviderContext:
    return ProviderContext("osprey", "osprey-minimax-h3", "MiniMax-H3")


def test_osprey_client_uses_dedicated_endpoint_and_key() -> None:
    assert osprey_client.endpoint == str(settings.OSPREY_ENDPOINT).rstrip("/")
    assert osprey_client.api_key == str(settings.OSPREY_API_KEY or "").strip()


def test_osprey_h3_supports_text_image_and_reference_content() -> None:
    request = VideoGenerateRequest(
        model="osprey-minimax-h3",
        prompt="A cinematic product shot",
        images=[
            {"url": "https://example.com/character.png", "role": "reference_image"},
            {"url": "https://example.com/scene.png", "role": "reference_image"},
        ],
    )

    params = OspreyH3.build_params(request, context())

    assert params["model"] == "MiniMax-H3"
    assert params["resolution"] == "2K"
    assert params["duration"] == 5
    assert params["content"][1]["role"] == "reference_image"
    assert params["content"][2]["role"] == "reference_image"


def test_video_factory_resolves_osprey_handler() -> None:
    handler, resolved = VideoFactory().get_model("osprey/osprey-minimax-h3")

    assert isinstance(handler, OspreyVideo)
    assert resolved.provider_code == "osprey"
    assert resolved.model_code == "osprey-minimax-h3"


@pytest.mark.parametrize("timeout", ["1800", "60"])
def test_osprey_poll_timeout_uses_osprey_setting(monkeypatch, timeout: str) -> None:
    monkeypatch.setattr(settings, "OSPREY_POLL_TIMEOUT_SECONDS", timeout)
    assert OspreyVideo._poll_timeout() == int(timeout)
