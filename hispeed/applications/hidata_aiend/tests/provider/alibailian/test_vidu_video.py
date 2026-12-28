import os

import pytest

from applications.hidata_aiend.src.factory.video_factory import video_factory
from applications.hidata_aiend.src.schema.video_schema import VideoGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException


@pytest.fixture(autouse=True)
def bailian_config(monkeypatch):
    monkeypatch.setenv("ALIBAILIAN_API_KEY", "test-api-key")
    monkeypatch.setenv("ALIBAILIAN_ENDPOINT", "https://dashscope.aliyuncs.com/api/v1")
    for key in os.environ.copy():
        if key.startswith("ALIBAILIAN_VIDU_Q3_"):
            monkeypatch.delenv(key)


def build(code, **params):
    provider, context = video_factory.get_model(f"alibailian/{code}")
    request = VideoGenerateRequest(model=context.model_ref, prompt="A cloud", **params)
    return provider.HTTP_BUILDERS[code].build_params(request, context)


FIRST = {"role": "first_frame", "url": "https://example.com/first.png"}
LAST = {"role": "last_frame", "url": "https://example.com/last.png"}


@pytest.mark.parametrize("tier", ["pro", "turbo"])
@pytest.mark.parametrize(
    ("mode", "upstream", "frames"),
    [
        ("t2v", "text2video", []),
        ("i2v", "img2video", [FIRST]),
        ("first-last", "start-end2video", [LAST, FIRST]),
    ],
)
def test_registered_route_and_payload(tier, mode, upstream, frames):
    payload = build(
        f"vidu-q3-{tier}-{mode}",
        images=frames,
        fps=24,
        seed=0,
        resolution="1080p",
        duration=16,
        generate_audio=True,
        watermark=True,
        ratio=None if frames else "1:1",
    )
    assert payload["model"] == f"vidu/viduq3-{tier}_{upstream}"
    expected_input = {"prompt": "A cloud"}
    parameters = {
        "resolution": "1080P",
        "duration": 16,
        "seed": 0,
        "watermark": True,
        "audio": True,
    }
    if frames:
        expected_input["media"] = [
            {"type": "image", "url": f["url"]} for f in (FIRST, LAST)[: len(frames)]
        ]
    else:
        parameters["size"] = "1808*1808"
    assert payload["parameters"] == parameters
    assert payload["input"] == expected_input


@pytest.mark.parametrize(
    ("mode", "params"),
    [
        ("t2v", {"images": [FIRST]}),
        ("t2v", {"duration": 17}),
        ("t2v", {"fps": 30}),
        ("t2v", {"resolution": "480p"}),
        ("t2v", {"ratio": "21:9"}),
        ("t2v", {"videos": ["https://example.com/ref.mp4"]}),
        ("i2v", {"images": [FIRST], "ratio": "1:1"}),
        ("i2v", {"images": [dict(FIRST, url="asset://asset-test")]}),
        ("first-last", {"images": [FIRST]}),
        ("first-last", {"images": [FIRST, FIRST]}),
    ],
)
def test_invalid_requests_fail_before_submission(mode, params):
    with pytest.raises(BusinessException) as error:
        build(f"vidu-q3-pro-{mode}", **params)
    assert error.value.status_code == 400
