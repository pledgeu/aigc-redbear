"""OpenAI Chat Completions with incremental deltas and durable background settlement."""
import asyncio
import json
import secrets
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.concurrency import run_in_threadpool

from ..service import open_chat_service as service


def frame(payload):
    # OpenAI's SDK treats an id-bearing comment heartbeat as an empty event.
    # Recovery uses the durable task ID / idempotency key, so omit SSE id fields.
    return 'data: ' + json.dumps(payload, ensure_ascii=False, separators=(',', ':')) + '\n\n'


def routes(authenticate, platform_route):
    class ChatRoute(platform_route):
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
        async def deltas():
            current, offset = task, 0
            created = int(time.time())
            yield ': accepted\n\n'
            while True:
                if await request.is_disconnected():
                    return
                try:
                    batch = await run_in_threadpool(service.events, current['task_id'], offset)
                    for event in batch:
                        yield frame({'id': 'chatcmpl-' + current['task_id'], 'object': 'chat.completion.chunk',
                                     'created': created, 'model': current['model'], **event})
                        offset += 1
                    current = await run_in_threadpool(service.get, caller, current['task_id'])
                    if current['status'] == 'succeeded':
                        # Drain deltas committed between the prior read and settlement.
                        remaining = await run_in_threadpool(service.events, current['task_id'], offset)
                        for event in remaining:
                            yield frame({'id': 'chatcmpl-' + current['task_id'], 'object': 'chat.completion.chunk',
                                         'created': created, 'model': current['model'], **event})
                            offset += 1
                        result = service.completion(current)
                        if offset > 0 and not result.get('hispeed_stream_complete', True):
                            yield frame({'error': {'code': 'chat_stream_gap',
                                'message': '增量输出中断，请读取原任务的完整结果', 'details': context}})
                            return
                        if offset == 0:
                            message = result['choices'][0]['message']
                            yield frame({'id': result['id'], 'object': 'chat.completion.chunk', 'created': result['created'],
                                         'model': current['model'], 'choices': [{'index': 0, 'delta': message,
                                             'finish_reason': result['choices'][0]['finish_reason']}]})
                        if (body.stream_options or {}).get('include_usage'):
                            yield frame({'id': result['id'], 'object': 'chat.completion.chunk', 'created': result['created'],
                                         'model': current['model'], 'choices': [], 'usage': result['usage']})
                        yield 'data: [DONE]\n\n'
                        return
                    if current['status'] in {'failed', 'cancelled'} or current.get('reconciliation_required'):
                        yield frame({'error': {'code': 'chat_task_incomplete',
                            'message': current.get('chat_error', {}).get('message', '聊天任务未完成，请查询原任务'),
                            'param': current.get('chat_error', {}).get('param'), 'details': context}})
                        return
                    if not batch:
                        yield ': keepalive\n\n'
                    await asyncio.sleep(0.25)
                except Exception:
                    yield frame({'error': {'code': 'chat_delivery_unavailable',
                        'message': '聊天连接中断，请查询原任务', 'details': context}})
                    return
        if body.stream:
            return StreamingResponse(deltas(), media_type='text/event-stream', headers=headers)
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
            return JSONResponse(result, headers=headers)
        except service.native.OpenError as error:
            error.details = {**(error.details or {}), **context}
            raise
        except Exception:
            raise service.native.OpenError(502, 'chat_output_unavailable', '聊天响应暂不可读，请查询原任务', details=context) from None
    return router
