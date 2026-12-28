"""Authenticated token streaming to the existing Common task worker."""
import json
import re
import time

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot
from ..utils.exception import BusinessException

router = APIRouter()


class ChatStreamRequest(BaseModel):
    connection: MediaConnectionSnapshot
    payload: dict
    client_request_id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$')


def encode(value):
    return 'data: ' + json.dumps(value, ensure_ascii=False, separators=(',', ':')) + '\n\n'


@router.post('/chat/stream')
def stream(request: ChatStreamRequest):
    from .open_media_controller import _address, _clients, _credential
    import httpx
    conn = request.connection
    if conn.protocol != 'token6688_runtime_v1' or conn.catalog.get('category') != 'chat':
        raise BusinessException('此连接不支持聊天流式输出', 422, submission_rejected=True)
    body = dict(request.payload)
    if body.get('model') != conn.upstream_model or not isinstance(body.get('messages'), list):
        raise BusinessException('聊天模型或消息与连接不符', 422, submission_rejected=True)
    body.update(stream=True, stream_options={'include_usage': True})
    target = httpx.URL(conn.base_url + '/v1/chat/completions')
    address, token = _address(target.host), _credential(conn)

    def events():
        started, received, pending = time.monotonic(), 0, []
        try:
            with _clients.lease(target.host, address, token) as client:
                with client.stream('POST', target.copy_with(host=address),
                                   headers={'Host': target.netloc.decode(), 'Authorization': 'Bearer ' + token,
                                            'Content-Type': 'application/json', 'Accept': 'text/event-stream',
                                            'Idempotency-Key': request.client_request_id},
                                   extensions={'sni_hostname': target.host}, json=body,
                                   timeout=httpx.Timeout(120, connect=10)) as response:
                    if response.status_code != 200:
                        parameter = None
                        raw = bytearray()
                        for chunk in response.iter_bytes(4096):
                            raw.extend(chunk)
                            if len(raw) > 8192:
                                break
                        try:
                            details = json.loads(raw).get('error', {})
                            candidate = details.get('param') if isinstance(details, dict) else None
                            if isinstance(candidate, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_.\[\]]{0,99}', candidate):
                                parameter = candidate
                        except (ValueError, AttributeError):
                            pass
                        yield encode({'error': {'code': 'upstream_chat_rejected', 'status': response.status_code,
                                                'param': parameter,
                                                'submission_rejected': response.status_code in {400,401,402,403,404,422,429}}})
                        return
                    request_id = response.headers.get('x-request-id', '')
                    yield encode({'hispeed_request_id': request_id[:200]})
                    for line in response.iter_lines():
                        received += len(line.encode())
                        if received > 8 * 1024 * 1024 or time.monotonic() - started > 600 or sum(map(len, pending)) > 1024 * 1024:
                            raise ValueError('Stream budget exceeded')
                        if line.startswith('data:'):
                            pending.append(line[5:].lstrip())
                        elif not line and pending:
                            data = '\n'.join(pending)
                            pending = []
                            if data == '[DONE]':
                                yield 'data: [DONE]\n\n'
                                return
                            parsed = json.loads(data)
                            if not isinstance(parsed, dict):
                                raise ValueError('Invalid stream frame')
                            yield encode(parsed)
                    raise ValueError('Stream ended before DONE')
        except BusinessException as error:
            yield encode({'error': {'code': 'upstream_chat_unavailable', 'status': error.status_code,
                                    'submission_rejected': error.submission_rejected}})
        except (httpx.HTTPError, ValueError, UnicodeError):
            yield encode({'error': {'code': 'upstream_stream_incomplete', 'status': 502,
                                    'submission_rejected': False}})
    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
