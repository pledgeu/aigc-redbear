"""OpenAI Chat Completions with incremental deltas and durable background settlement."""
import asyncio
import json
import secrets
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic_core import to_json
from starlette.concurrency import run_in_threadpool

from applications.hidata_backend.shared.providers.open_chat_protocol import public_choices, public_usage
from ..service import open_chat_service as service
from ..service.open_chat_events import MAX_EVENTS, PAGE_SIZE
from .open_platform_route import PlatformRoute
from ..utils.inference_metrics import stream_frame

STREAM_WAIT_SECONDS = 660
REPLAY_FRAMES = 16
REPLAY_CHARS = 8192  # At most 32 KiB of UTF-8, apart from an individual large frame.


def frame(payload):
    # OpenAI's SDK treats an id-bearing comment heartbeat as an empty event.
    # Recovery uses the durable task ID / idempotency key, so omit SSE id fields.
    stream_frame(payload)
    return 'data: ' + to_json(payload).decode() + '\n\n'


def _replay_choices(result):
    """Reconstruct a single delta only when the settled receipt has replayable content."""
    choice = result['choices'][0]
    message = dict(choice['message'])
    if (choice.get('index') != 0 or not isinstance(result.get('usage'), dict)
            or not any(message.get(k) for k in ('content', 'reasoning_content', 'refusal', 'tool_calls'))):
        raise ValueError('Incomplete chat receipt')
    if message.get('tool_calls'):
        message['tool_calls'] = [dict(tool, index=i) for i, tool in enumerate(message['tool_calls'])]
    return public_choices([{'index': 0, 'delta': message, 'finish_reason': choice['finish_reason']}])


async def deltas(request, caller, task, context, options):
    """Read at most one page at a time. Only a settled, complete replay ends in DONE."""
    deadline = request.state.open_chat_started + STREAM_WAIT_SECONDS
    task_id = task['task_id']
    created = int(time.time())
    offset = 0
    finish_reason = None
    yield ': accepted\n\n'
    try:
        # An idempotent replay already includes the committed receipt.
        result = service.completion(task) if task.get('status') == 'succeeded' else None
        while not await request.is_disconnected():
            if time.monotonic() >= deadline:
                yield frame({'error': {'code': 'chat_pending', 'message': '流式等待超时，请查询原任务',
                                       'details': context}})
                return
            current, batch = await run_in_threadpool(service.stream_page, caller, task_id, offset, result is not None)
            if current is not None and current['status'] == 'succeeded':
                result = service.completion(current)
            if offset + len(batch) > MAX_EVENTS:
                raise ValueError('Unexpected chat event count')
            pending: list[str] = []
            buffered = 0
            for event in batch:
                choices = public_choices(event['choices'])
                if choices and choices[0]['finish_reason']:
                    finish_reason = choices[0]['finish_reason']
                piece = frame({'id': 'chatcmpl-' + task_id, 'object': 'chat.completion.chunk',
                               'created': created, 'model': task['model'], 'choices': choices})
                offset += 1
                # Live events and the initial role/content are sent immediately.
                # Group only already-settled frames within the current authorized page.
                if pending and (len(pending) >= REPLAY_FRAMES or buffered + len(piece) > REPLAY_CHARS):
                    yield ''.join(pending)
                    pending.clear()
                    buffered = 0
                if result is None or offset <= 2 or len(piece) > REPLAY_CHARS:
                    yield piece
                else:
                    pending.append(piece)
                    buffered += len(piece)
            if pending:
                yield ''.join(pending)

            if result is not None:
                if len(batch) == PAGE_SIZE:
                    continue
                choice = result['choices'][0]
                if offset and (not result.get('hispeed_stream_complete', True)
                               or result.get('hispeed_stream_events', offset) != offset
                               or finish_reason != choice['finish_reason']):
                    yield frame({'error': {'code': 'chat_stream_gap',
                        'message': '增量输出中断，请读取原任务的完整结果', 'details': context}})
                    return
                if offset == 0:
                    yield frame({'id': result['id'], 'object': 'chat.completion.chunk', 'created': result['created'],
                                 'model': task['model'], 'choices': _replay_choices(result)})
                if options.get('include_usage'):
                    yield frame({'id': result['id'], 'object': 'chat.completion.chunk', 'created': result['created'],
                                 'model': task['model'], 'choices': [], 'usage': public_usage(result['usage'])})
                yield 'data: [DONE]\n\n'
                return

            if current['status'] in {'failed', 'cancelled'} or current.get('reconciliation_required'):
                diagnostic = current.get('chat_error', {})
                yield frame({'error': {'code': 'chat_task_incomplete',
                    'message': diagnostic.get('message', '聊天任务未完成，请查询原任务'),
                    'param': diagnostic.get('param'), 'details': context}})
                return
            if not batch:
                yield ': keepalive\n\n'
            if len(batch) < PAGE_SIZE:
                await asyncio.sleep(0.25)
    except Exception:
        yield frame({'error': {'code': 'chat_delivery_unavailable',
            'message': '聊天连接中断，请查询原任务', 'details': context}})


def routes(authenticate):
    class ChatRoute(PlatformRoute):
        def validation_error(self, exc):
            issue = next((item for item in exc.errors() if len(item['loc']) > 1 and item['loc'][0] == 'body'), None)
            field = str(issue['loc'][1]) if issue else None
            return service.native.OpenError(422, 'invalid_request', '请检查 model、messages、工具参数与输出 token 上限',
                                            details={'param': field} if field else None)
        def get_route_handler(self):
            handler = super().get_route_handler()
            async def handle(request):
                request.scope.setdefault('state', {})['open_chat_started'] = time.monotonic()
                received = 0
                receive = request.receive
                async def bounded_receive():
                    nonlocal received
                    message = await receive()
                    received += len(message.get('body', b''))
                    if received > 128 * 1024:
                        raise service.native.OpenError(413, 'request_too_large', '聊天请求不得超过 128 KiB')
                    return message
                response = await handler(Request(request.scope, bounded_receive))
                if response.status_code < 400:
                    return response
                body = json.loads(response.body)
                error = body['error']
                error['type'] = 'server_error' if response.status_code >= 500 else 'invalid_request_error'
                error['param'] = error.get('details', {}).get('param')
                headers = {k:v for k,v in response.headers.items() if k.lower() != 'content-length'}
                if error.get('details', {}).get('task_id'):
                    headers['x-should-retry'] = 'false'
                return JSONResponse(body, status_code=response.status_code, headers=headers)
            return handle
    router = APIRouter(route_class=ChatRoute)

    @router.post('/chat/completions')
    async def chat(request: Request, body: service.ChatRequest, caller=Depends(authenticate),
                   idempotency_key: Annotated[str | None, Header(alias='Idempotency-Key', min_length=8,
                       max_length=128, pattern=r'^[A-Za-z0-9][A-Za-z0-9._:-]*$')] = None):
        identity = idempotency_key or 'chat-' + secrets.token_urlsafe(24)
        task = await run_in_threadpool(service.create, caller, body, identity)
        context = {'task_id': task['task_id'], 'status_url': task['status_url'], 'idempotency_key': identity}
        headers = {'Idempotency-Key': identity, 'X-HiSpeed-Task-ID': task['task_id'],
                   'X-HiSpeed-Status-URL': task['status_url'], 'Cache-Control': 'no-store',
                   'X-Accel-Buffering': 'no'}
        if body.stream:
            return StreamingResponse(deltas(request, caller, task, context, body.stream_options or {}),
                                     media_type='text/event-stream', headers=headers)
        deadline = request.state.open_chat_started + 180
        try:
            while task['status'] in {'queued', 'running'}:
                if task.get('reconciliation_required'):
                    raise service.native.OpenError(502, 'chat_reconciliation_required', '聊天回执待核实，请查询原任务', details=context)
                if time.monotonic() >= deadline or await request.is_disconnected():
                    raise service.native.OpenError(504, 'chat_pending', '聊天仍在执行，请查询原任务', details=context)
                task = await run_in_threadpool(service.get, caller, task['task_id'])
                if task['status'] in {'queued', 'running'}:
                    await asyncio.sleep(0.2)
            if task['status'] != 'succeeded':
                diagnostic = task.get('chat_error', {})
                raise service.native.OpenError(502, diagnostic.get('code', 'chat_failed'),
                    diagnostic.get('message', '聊天任务失败，请查询原任务'), details={**context, 'param': diagnostic.get('param')})
            result = service.completion(task)
            result.pop('hispeed_stream_complete', None)
            result.pop('hispeed_stream_events', None)
            result['usage'] = public_usage(result.get('usage', {}))
            return JSONResponse(result, headers=headers)
        except service.native.OpenError as error:
            error.details = {**(error.details or {}), **context}
            raise
        except Exception:
            raise service.native.OpenError(502, 'chat_output_unavailable', '聊天响应暂不可读，请查询原任务', details=context) from None
    return router
