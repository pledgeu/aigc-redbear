from unittest.mock import Mock

import pytest

from applications.hidata_aiend.src.provider.tencent_tokenhub import (
    tencent_image as module,
)
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.schema.provider_schema import ProviderContext
from applications.hidata_aiend.src.utils.exception import BusinessException


def context(code):
    return ProviderContext(
        provider_code="tencent_tokenhub", model_code=code, model_id="configured"
    )


@pytest.mark.parametrize("code", ["hy-image-3-0", "hy-image-3-5-preview"])
def test_paid_post_once_and_normalized_result(monkeypatch, code):
    monkeypatch.setenv("TENCENT_TOKENHUB_API_KEY", "test-only")
    monkeypatch.setenv("TENCENT_TOKENHUB_ENDPOINT", "https://tokenhub.tencentmaas.com")
    image = {"url": "https://example.com/final.png", "width": 1024, "height": 1024}
    payload = (
        {"request_id": "trace-1", "data": [image]}
        if code.endswith("0")
        else {"request_id": "trace-1", "choices": [{"delta": {"image": image}}]}
    )
    post = Mock(return_value=Mock(status_code=200, headers={}, json=lambda: payload))
    monkeypatch.setattr(module.requests, "post", post)
    job = module.TencentImage().submit_job(
        ImageGenerateRequest(model=code, prompt="cat", size="1k"), context(code)
    )
    assert job.state == "completed" and job.provider_task_id == "trace-1"
    assert job.result["images"][0]["url"] == image["url"]
    assert post.call_count == 1 and post.call_args.kwargs["allow_redirects"] is False
    with pytest.raises(BusinessException):
        module.TencentImage().poll_job(job.provider_task_id, {}, context(code))
    assert post.call_count == 1


def test_validation_precedes_transport_and_no_auto_retry(monkeypatch):
    post = Mock(side_effect=module.requests.Timeout("private transport detail"))
    monkeypatch.setattr(module.requests, "post", post)
    monkeypatch.setenv("TENCENT_TOKENHUB_API_KEY", "test-only")
    with pytest.raises(BusinessException):
        module.TencentImage().generate(
            ImageGenerateRequest(model="hy-image-3-0", prompt="cat", size="4k"),
            context("hy-image-3-0"),
        )
    assert post.call_count == 0
    with pytest.raises(BusinessException) as error:
        module.TencentImage().generate(
            ImageGenerateRequest(model="hy-image-3-0", prompt="cat"),
            context("hy-image-3-0"),
        )
    assert post.call_count == 1 and "private" not in str(error.value)
