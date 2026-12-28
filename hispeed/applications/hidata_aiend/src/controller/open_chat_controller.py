"""Authenticated token streaming to the existing Common task worker."""
from decimal import Decimal
import json
import re
import time

from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot
from ..utils.exception import BusinessException


class ChatStreamRequest(BaseModel):
    connection: MediaConnectionSnapshot
    payload: dict
    client_request_id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,100}$')


def encode(value):
    return 'data: ' + json.dumps(value, ensure_ascii=False, separators=(',', ':'), default=str, allow_nan=False) + '\n\n'


MAX_FRAME_BYTES = 1024 * 1024
MAX_STREAM_BYTES = 8 * MAX_FRAME_BYTES


def event_data(response, started):
    """Bound incomplete lines too. iter_lines() can buffer an entire unterminated response."""
    received = frame_bytes = 0
    line = bytearray()
    pending: list[bytes] = []
    after_cr = False
    for chunk in response.iter_bytes():
        received += len(chunk)
        if received > MAX_STREAM_BYTES or time.monotonic() - started > 600:
            raise ValueError('Stream budget exceeded')
        start = 0
        for delimiter in re.finditer(br'[\r\n]', chunk):
            line.extend(chunk[start:delimiter.start()])
            start = delimiter.end()
            if after_cr and not line and delimiter[0] == b'\n':
                after_cr = False
                continue
            after_cr = delimiter[0] == b'\r'
            frame_bytes += len(line) + 1
            if frame_bytes > MAX_FRAME_BYTES:
                raise ValueError('Frame budget exceeded')
            if not line:
                if pending:
                    yield b'\n'.join(pending).decode('utf-8')
                    pending.clear()
                frame_bytes = 0
            elif line.startswith(b'data:'):
                pending.append(bytes(line[5:]).lstrip())
            line.clear()
        if start < len(chunk):
            after_cr = False
            line.extend(chunk[start:])
            if len(line) + frame_bytes > MAX_FRAME_BYTES:
                raise ValueError('Line budget exceeded')


def provider_event(data):
    # Receipt decimals must survive the internal JSON hop without a binary float conversion.
    parsed = json.loads(data, parse_float=Decimal)
    if not isinstance(parsed, dict) or parsed.get('error') or 'hispeed_request_id' in parsed:
        # Once HTTP 200 is observed, an in-band failure is never proof of non-execution.
        raise ValueError('Unconfirmed chat stream')
    usage = parsed.get('usage')
    if isinstance(usage, dict) and isinstance(usage.get('cost_rmb'), Decimal):
        usage['cost_rmb'] = str(usage['cost_rmb'])
    return {key: parsed[key] for key in ('choices', 'usage') if key in parsed}


def stream(request: ChatStreamRequest, *, resolve, clients, credential):
    import httpx
    conn = request.connection
    if conn.protocol != 'token6688_runtime_v1' or conn.catalog.get('category') != 'chat':
        raise BusinessException('此连接不支持聊天流式输出', 422, submission_rejected=True)
    body = dict(request.payload)
    if body.get('model') != conn.upstream_model or not isinstance(body.get('messages'), list):
        raise BusinessException('聊天模型或消息与连接不符', 422, submission_rejected=True)
    body.update(stream=True, stream_options={'include_usage': True})
    target = httpx.URL(conn.base_url + '/v1/chat/completions')
    address, token = resolve(target.host), credential(conn)

    def events():
        started = time.monotonic()
        try:
            with clients.lease(target.host, address, token) as client:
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
                    for data in event_data(response, started):
                        if data == '[DONE]':
                            yield 'data: [DONE]\n\n'
                            return
                        yield encode(provider_event(data))
                    raise ValueError('Stream ended before DONE')
        except BusinessException as error:
            yield encode({'error': {'code': 'upstream_chat_unavailable', 'status': error.status_code,
                                    'submission_rejected': error.submission_rejected}})
        except (httpx.HTTPError, ValueError, UnicodeError):
            yield encode({'error': {'code': 'upstream_stream_incomplete', 'status': 502,
                                    'submission_rejected': False}})
    return StreamingResponse(events(), media_type='text/event-stream',
                             headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'})
