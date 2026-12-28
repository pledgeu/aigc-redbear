"""Exercise the internal HTTP stream parser, including its real requests boundary."""
from types import SimpleNamespace
import pytest
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import AiendClient, AiendClientError


@pytest.mark.parametrize('mode', ['complete', 'truncated', 'rejected', 'unsubmitted'])
def test_chat_transport_is_pinned_to_internal_service_without_proxy_or_post_retry(monkeypatch, mode):
    import requests
    monkeypatch.setenv('AIEND_INTERNAL_SERVICE_SECRET','internal-service-test-secret')
    calls=[]
    class Response:
        status_code=503 if mode=='unsubmitted' else 200
        def iter_content(self, size):yield b'{"data":{"submission_rejected":true}}'
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def iter_lines(self):
            if mode=='rejected':
                yield b'data: {"error":{"status":429,"submission_rejected":true,"param":"top_p"}}'
                return
            yield b'data: {"hispeed_request_id":"upstream-request-123"}'
            yield b'data: {"choices":[{"index":0,"delta":{"content":"Hello"},"finish_reason":"stop"}]}'
            if mode=='complete':yield b'data: [DONE]'
    class Session:
        trust_env=True
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def post(self,url,**kwargs):
            assert self.trust_env is False
            assert url=='http://aiend.test/internal/open-media/chat/stream'
            assert kwargs['stream'] and not kwargs['allow_redirects']
            assert kwargs['headers']['X-Service-Secret']=='internal-service-test-secret'
            calls.append(kwargs);return Response()
    monkeypatch.setattr(requests,'Session',Session)
    client=AiendClient();client.base_url='http://aiend.test'
    stream=client.stream_chat({'protocol':'fixture'},{'messages':[]},'chat-task-one')
    if mode=='complete':
        assert list(stream)[1]['choices'][0]['delta']['content']=='Hello'
    else:
        with pytest.raises(AiendClientError) as error:list(stream)
        assert error.value.submission_rejected is (mode in {'rejected','unsubmitted'})
        if mode=='rejected':assert error.value.parameter=='top_p'
    assert len(calls)==1
