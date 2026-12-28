"""A received content refusal must survive the adapter as a definitive failure."""
from contextlib import contextmanager
from types import SimpleNamespace
import httpx
import pytest
from applications.hidata_aiend.src.provider.apiyi.apiyi_image import ApiyiImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.src.utils.exception import BusinessException

@pytest.mark.parametrize('payload, expected', [
    ({'promptFeedback': {'blockReason': 'SAFETY'}}, 'INPUT_CONTENT_POLICY_VIOLATION'),
    ({'candidates': [{'finishReason': 'IMAGE_SAFETY'}]}, 'OUTPUT_CONTENT_POLICY_VIOLATION'),
    ({'candidates': [{'finishReason': 'STOP', 'content': {'parts': [{'text': 'No image today'}]}}]}, 'PROVIDER_NO_IMAGE'),
])
def test_received_failure_is_not_submission_unknown(monkeypatch, payload, expected):
    @contextmanager
    def stream(*args, **kwargs):
        yield httpx.Response(200, json=payload, headers={'x-request-id': 'req-123'})
    monkeypatch.setattr(httpx, 'stream', stream)
    monkeypatch.setattr(ApiyiImage, 'connection_config', staticmethod(lambda: ('https://example.com', 'test')))
    context = SimpleNamespace(model_code='nano-banana-pro-text-to-image', model_id='gemini-test')
    with pytest.raises(BusinessException) as caught:
        ApiyiImage().generate(ImageGenerateRequest(model=context.model_code, prompt='test'), context)
    assert caught.value.status_code == 422
    assert caught.value.provider_error['error_code'] == expected
    assert caught.value.provider_error['provider_request_id'] == 'req-123'

@pytest.mark.parametrize('status,payload,expected_status,code', [
    (400, {'error': {'code': 'content_policy_violation', 'message': 'secret prompt sk-test https://example.com/private'}}, 422, 'CONTENT_POLICY_VIOLATION'),
    (429, {'error': {'code': 'rate_limit_exceeded'}}, 429, 'PROVIDER_HTTP_ERROR'),
    (500, {'error': {'message': 'internal error'}}, 424, 'PROVIDER_HTTP_ERROR'),
    (200, {}, 424, 'PROVIDER_INVALID_RESPONSE'),
    (200, {'candidates': 'invalid'}, 424, 'PROVIDER_INVALID_RESPONSE'),
    (200, {'candidates': [{'finishReason': 'NO_IMAGE'}]}, 422, 'PROVIDER_NO_IMAGE'),
    (200, {'promptFeedback': {'blockReason': 'OTHER'}}, 422, 'PROVIDER_CONTENT_BLOCKED'),
])
def test_errors_are_distinct_and_do_not_leak_input(monkeypatch, caplog, status, payload, expected_status, code):
    @contextmanager
    def stream(*args, **kwargs):
        yield httpx.Response(status, json=payload, headers={'x-request-id': 'req-456'})
    monkeypatch.setattr(httpx, 'stream', stream)
    monkeypatch.setattr(ApiyiImage, 'connection_config', staticmethod(lambda: ('https://example.com', 'test')))
    context = SimpleNamespace(model_code='nano-banana-pro-text-to-image', model_id='gemini-test')
    with pytest.raises(BusinessException) as caught:
        ApiyiImage().generate(ImageGenerateRequest(model=context.model_code, prompt='secret prompt'), context)
    assert caught.value.status_code == expected_status
    assert caught.value.provider_error['error_code'] == code
    combined = str(caught.value.provider_error) + str(caught.value) + caplog.text
    for secret in ['secret prompt', 'sk-test', 'https://example.com/private']:
        assert secret not in combined
    if status == 500:
        assert not caught.value.submission_rejected
