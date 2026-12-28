"""Register OpenAI image paths on the original /api/open/v1 router."""
import asyncio
import json
import logging
import os
import secrets
import time
from typing import Annotated
from fastapi import APIRouter,Depends,Header,Path,Query,Request
from fastapi.responses import JSONResponse,StreamingResponse
from starlette.concurrency import run_in_threadpool
from ..schema.open_platform_schema import OpenAIImageRequest
from pydantic import ValidationError
from ..service import openai_image_service as service
logger=logging.getLogger('hidata.common.openai_images')


def wait_seconds():
    try:
        value=float(os.environ.get('HISPEED_OPENAI_SYNC_WAIT_SECONDS','180'))
        return value if 0<=value<=300 else 180
    except ValueError:return 180


def routes(authenticate,platform_route):
    class OpenAIImageRoute(platform_route):
        def validation_error(self, exc):
            for issue in exc.errors():
                loc = issue['loc']
                if len(loc) == 2 and loc[0] == 'body' and loc[1] in OpenAIImageRequest.model_fields:
                    field = loc[1]
                    return service.native.OpenError(422, 'invalid_request', f'请检查图片请求参数 {field} 的值或类型',
                                                    details={'param': field})
            return super().validation_error(exc)

        def get_route_handler(self):
            handler=super().get_route_handler()
            async def handle(request):
                request.state.openai_image_started_at = time.monotonic()
                received = 0
                receive = request.receive
                async def bounded_receive():
                    nonlocal received
                    message = await receive()
                    received += len(message.get('body', b''))
                    if received > 64 * 1024 * 1024:
                        raise service.native.OpenError(413, 'request_too_large', '图片请求不得超过 64 MiB')
                    return message
                request = Request(request.scope, bounded_receive)
                response=await handler(request)
                if response.status_code<400:return response
                payload=json.loads(response.body)
                error=payload['error']
                error['type']='server_error' if response.status_code>=500 else 'invalid_request_error'
                error['param']=error.get('details', {}).get('param')
                # OpenAI SDKs otherwise retry 409/429/5xx automatically. An
                # accepted task must remain singular even if inline waiting fails.
                headers={k:v for k,v in response.headers.items() if k.lower()!='content-length'}
                if error.get('details',{}).get('task_id'):headers['x-should-retry']='false'
                return JSONResponse(status_code=response.status_code,content=payload,headers=headers)
            return handle
    router=APIRouter(route_class=OpenAIImageRoute)

    @router.post('/images/generations')
    async def generate(request:Request,body:OpenAIImageRequest,caller=Depends(authenticate),
        idempotency_key:Annotated[str|None,Header(alias='Idempotency-Key',min_length=8,max_length=128,
            pattern=r'^[A-Za-z0-9][A-Za-z0-9._:-]*$')]=None):
        identity=idempotency_key or 'openai-image-'+secrets.token_urlsafe(24)
        if body.stream and body.response_format != 'b64_json':
            service.unsupported('response_format')
        task=await run_in_threadpool(service.create,caller,body,identity)
        return await respond(request, body, caller, identity, task, 'image_generation')

    async def respond(request, body, caller, identity, task, event_type):
        if body.stream:
            return stream_result(request, body, caller, identity, task, event_type)
        try:
            deadline=request.state.openai_image_started_at+wait_seconds()
            while task['status'] in {'queued','running'}:
                remaining=deadline-time.monotonic()
                if remaining<=0 or await request.is_disconnected():raise service.pending(task)
                task=await run_in_threadpool(service.get,caller,task['task_id'])
                remaining=deadline-time.monotonic()
                if task['status'] in {'queued','running'} and remaining>0:
                    await asyncio.sleep(min(1,remaining))
            if task['status']!='succeeded':
                raise service.native.OpenError(502,'image_generation_failed','图片生成失败，请按任务 ID 查询详情',details=service.context(task))
            result=await service.result(caller,task,body.response_format,str(request.base_url).rstrip('/'))
            return JSONResponse(content=result,headers={'Idempotency-Key':identity,'X-HiSpeed-Task-ID':task['task_id'],
                'X-HiSpeed-Status-URL':task['status_url']})
        except service.native.OpenError as error:
            error.details={**(error.details or {}),**service.context(task),'idempotency_key':identity}
            raise
        except Exception as error:
            logger.error('openai_image_result_unavailable',extra={'exception_type':type(error).__name__})
            raise service.native.OpenError(502,'image_result_unavailable',
                '图片任务已受理，结果暂不可读取，请查询原任务，不要更换幂等键重提',
                details={**service.context(task),'idempotency_key':identity}) from None

    @router.get('/images/results/{task_id}/{file_id}',response_class=StreamingResponse,include_in_schema=False)
    def download(task_id:Annotated[str,Path(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')],
        file_id:Annotated[int,Path(gt=0)],token:Annotated[str,Query(min_length=1,max_length=2048)],
        range_header:Annotated[str|None,Header(alias='Range')]=None):
        return service.media.ticket_download(token,task_id,file_id,range_header)

    @router.post('/images/edits')
    async def edits(request: Request, caller=Depends(authenticate),
        idempotency_key:Annotated[str|None,Header(alias='Idempotency-Key',min_length=8,max_length=128,
            pattern=r'^[A-Za-z0-9][A-Za-z0-9._:-]*$')]=None):
        from ..service import openai_image_inputs as assets
        identity = idempotency_key or 'openai-edit-' + secrets.token_urlsafe(24)
        try:
            options, inputs, mask = await assets.parse(request)
            try:
                body = OpenAIImageRequest.model_validate(options)
            except ValidationError:
                raise service.native.OpenError(422, 'invalid_request', '请检查图片编辑参数的名称和值') from None
            if body.stream and body.response_format != 'b64_json':
                service.unsupported('response_format')
            task = await run_in_threadpool(service.create_edit, caller, body, inputs, mask, identity)
            return await respond(request, body, caller, identity, task, 'image_edit')
        finally:
            await request.close()

    return router


def stream_result(request, body, caller, identity, task, event_type):
    from io import BytesIO
    import base64
    from PIL import Image
    context = {**service.context(task), 'idempotency_key': identity}
    async def events():
        current = task
        yield ': accepted\n\n'
        try:
            deadline = request.state.openai_image_started_at + wait_seconds()
            while current['status'] in {'queued', 'running'}:
                if await request.is_disconnected():
                    return
                if time.monotonic() >= deadline:
                    raise service.pending(current)
                current = await run_in_threadpool(service.get, caller, current['task_id'])
                if current['status'] in {'queued', 'running'}:
                    yield ': keepalive\n\n'
                    await asyncio.sleep(1)
            if current['status'] != 'succeeded':
                raise service.native.OpenError(502, 'image_generation_failed', '图片任务未成功，请查询原任务')
            result = await service.result(caller, current, 'b64_json', str(request.base_url).rstrip('/'))
            for index, row in enumerate(result['data']):
                raw = base64.b64decode(row['b64_json'], validate=True)
                with Image.open(BytesIO(raw)) as image:
                    size = f'{image.width}x{image.height}'
                    fmt = image.format.lower()
                    transparent = image.mode in {'RGBA', 'LA'} and image.getextrema()[-1][0] < 255
                value = {'type': event_type + '.completed', 'b64_json': row['b64_json'],
                         'created_at': result['created'], 'size': size, 'output_format': fmt,
                         'background': 'transparent' if transparent else 'opaque',
                         'quality': current.get('parameters', {}).get('quality', 'auto'),
                         'usage': None, 'image_index': index, **context}
                yield 'event: ' + value['type'] + '\ndata: ' + json.dumps(value, separators=(',', ':')) + '\n\n'
        except service.native.OpenError as error:
            value = {'type': 'error', 'code': error.code, 'message': error.message, 'details': context}
            yield 'event: error\ndata: ' + json.dumps(value, ensure_ascii=False) + '\n\n'
        except Exception:
            value = {'type': 'error', 'code': 'image_result_unavailable',
                     'message': '结果暂不可读取，请查询原任务', 'details': context}
            yield 'event: error\ndata: ' + json.dumps(value, ensure_ascii=False) + '\n\n'
    return StreamingResponse(events(), media_type='text/event-stream',
        headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no', 'Idempotency-Key': identity,
                 'X-HiSpeed-Task-ID': task['task_id'], 'X-HiSpeed-Status-URL': task['status_url']})
