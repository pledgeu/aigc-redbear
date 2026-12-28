"""Consume supplier tokens in the durable worker, independently of HTTP clients."""
import json
import logging

from applications.hidata_backend.shared.providers.token6688 import amount
from ..config.aiend_client import aiend_client, AiendClientError
from . import open_chat_events
from .open_chat_task_contract import number

logger = logging.getLogger('hidata.common.open_chat')


def consume(task, connection, *, connection_snapshot=None):
    try:
        return _consume(task, connection, connection_snapshot=connection_snapshot)
    except AiendClientError as error:
        from django.db import transaction
        from ..model.open_platform_model import OpenGeneration
        with transaction.atomic():
            link = OpenGeneration.objects.select_for_update().filter(task_id=task.pk).first()
            if link:
                link.snapshot = {**link.snapshot, 'chat_error': {'code': error.error_code,
                    'message': error.message, 'status': error.status_code, 'param': getattr(error, 'parameter', None)}}
                link.save(update_fields=['snapshot'])
        raise


def _consume(task, connection, *, connection_snapshot=None):
    from .open_media_connection_service import snapshot
    from applications.hidata_backend.shared.providers.open_chat_protocol import CHAT_FIELDS
    allowed = set(CHAT_FIELDS) | {'max_tokens', 'temperature', 'reasoning_effort', 'thinking'}
    payload = {name: value for name, value in task.params.items() if name in allowed}
    payload.setdefault('messages', [{'role': 'user', 'content': task.prompt}])
    payload.update(model=connection.upstream_model, stream=True)
    completion_id = 'chatcmpl-' + number(task)
    content, reasoning, refusal, tools = [], [], [], {}
    usage, finish_reason, request_id = None, None, ''
    total, count = 0, 0
    try:
        # A broken event store is rejected before a paid request can begin.
        total, count = open_chat_events.publish(number(task), {'choices': [
            {'index': 0, 'delta': {'role': 'assistant'}, 'finish_reason': None}]}, total_bytes=total, event_count=count)
    except Exception as error:
        raise AiendClientError('流式事件服务暂不可用', 'CHAT_EVENTS_UNAVAILABLE', 503, submission_rejected=True) from error
    publishing = True
    for event in aiend_client.stream_chat(connection_snapshot if connection_snapshot is not None else snapshot(connection), payload, number(task)):
        if 'hispeed_request_id' in event:
            request_id = event['hispeed_request_id']
            if request_id:
                from django.db import transaction
                from ..model.open_platform_model import OpenGeneration
                with transaction.atomic():
                    link = OpenGeneration.objects.select_for_update().filter(task_id=task.pk).first()
                    if link:
                        link.snapshot = {**link.snapshot, 'chat_supplier_request_id': request_id}
                        link.save(update_fields=['snapshot'])
            continue
        if isinstance(event.get('usage'), dict):
            usage = {**(usage or {}), **event['usage']}
        choices = event.get('choices', [])
        if not isinstance(choices, list):
            raise ValueError('Invalid chat choices')
        for choice in choices:
            if not isinstance(choice, dict) or choice.get('index', 0) != 0:
                raise ValueError('Only one completion choice is supported')
            delta = choice.get('delta') or {}
            for field, output in [('content', content), ('reasoning_content', reasoning), ('refusal', refusal)]:
                value = delta.get(field)
                if value is not None:
                    if not isinstance(value, str):
                        raise ValueError('Invalid chat delta')
                    output.append(value)
            for part in delta.get('tool_calls') or []:
                index = part.get('index')
                if type(index) is not int or not 0 <= index < 64:
                    raise ValueError('Invalid tool call index')
                tool = tools.setdefault(index, {'id': '', 'type': 'function', 'function': {'name': '', 'arguments': ''}})
                if part.get('id'):
                    tool['id'] = part['id']
                fn = part.get('function') or {}
                tool['function']['name'] += fn.get('name', '')
                tool['function']['arguments'] += fn.get('arguments', '')
            if choice.get('finish_reason'):
                finish_reason = choice['finish_reason']
        # Cost receipts and supplier balances never enter the public stream.
        public = {'choices': choices}
        if choices and publishing:
            try:
                total, count = open_chat_events.publish(number(task), public, total_bytes=total, event_count=count)
            except Exception:
                publishing = False
                logger.warning('chat_event_delivery_unavailable')
                # Continue consuming. A downstream delivery failure cannot discard
                # the supplier cost receipt or restart a paid inference.
        if sum(map(len, content + reasoning + refusal)) > 1024 * 1024 or len(json.dumps(tools)) > 1024 * 1024:
            raise ValueError('Chat output exceeds supported limits')
    if not usage or usage.get('cost_currency') != 'CNY' or not finish_reason:
        raise AiendClientError('聊天费用或完成回执待核实', 'CHAT_RECEIPT_UNAVAILABLE', 502)
    cost = amount(usage['cost_rmb'])
    public_usage = {name: usage[name] for name in ('prompt_tokens', 'completion_tokens', 'total_tokens',
        'prompt_tokens_details', 'completion_tokens_details') if name in usage}
    message = {'role': 'assistant', 'content': ''.join(content) if content else None}
    if reasoning:
        message['reasoning_content'] = ''.join(reasoning)
    if refusal:
        message['refusal'] = ''.join(refusal)
    if tools:
        message['tool_calls'] = [tools[index] for index in sorted(tools)]
    completion = {'id': completion_id, 'object': 'chat.completion', 'created': int(task.created_at.timestamp()),
                  'choices': [{'index': 0, 'message': message, 'finish_reason': finish_reason}],
                  'usage': public_usage, 'hispeed_stream_complete': publishing}
    return {'provider_task_id': 'sync-' + number(task), 'state': 'completed',
            'result': {'provider_name': 'open_media_v1', 'model': connection.upstream_model,
                       'content': json.dumps(completion, ensure_ascii=False),
                       'usage': {'provider_cost_cny': str(cost), 'generation_calls': 1},
                       'provider_metadata': {'category': 'chat', 'request_id': request_id}}}
