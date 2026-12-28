"""Consume supplier tokens in the durable worker, independently of HTTP clients."""
import json
import logging
from typing import Any

from applications.hidata_backend.shared.providers.open_chat_protocol import CHAT_FIELDS, public_choices, public_usage
from applications.hidata_backend.shared.providers.token6688 import amount
from ..config.aiend_client import aiend_client, AiendClientError
from . import open_chat_events
from ..utils import inference_metrics as metrics
from .open_task_contract import number

logger = logging.getLogger('hidata.common.open_chat')


@metrics.measure("aiend", "chat")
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
    allowed = set(CHAT_FIELDS) | {'max_tokens', 'temperature', 'reasoning_effort', 'thinking'}
    payload = {name: value for name, value in task.params.items() if name in allowed}
    payload.setdefault('messages', [{'role': 'user', 'content': task.prompt}])
    payload.update(model=connection.upstream_model, stream=True)
    completion_id = 'chatcmpl-' + number(task)
    content: list[str] = []
    reasoning: list[str] = []
    refusal: list[str] = []
    tools: dict[int, dict[str, Any]] = {}
    usage, finish_reason, request_id = None, None, ''
    total = count = text_chars = tool_chars = 0
    try:
        # A broken event store is rejected before a paid request can begin.
        total, count = open_chat_events.publish(number(task), {'choices': [
            {'index': 0, 'delta': {'role': 'assistant'}, 'finish_reason': None}]}, total_bytes=total, event_count=count)
    except Exception as error:
        raise AiendClientError('流式事件服务暂不可用', 'CHAT_EVENTS_UNAVAILABLE', 503, submission_rejected=True) from error
    publishing = True
    started = metrics.perf_counter() if metrics.enabled() else None
    ttft = None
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
            incoming = event['usage']
            if (incoming.get('cost_currency', 'CNY') != 'CNY' or
                    'cost_rmb' in incoming and usage and 'cost_rmb' in usage and
                    amount(incoming['cost_rmb']) != amount(usage['cost_rmb'])):
                raise AiendClientError('聊天费用回执不一致，待核实', 'CHAT_RECEIPT_CONFLICT', 502)
            usage = {**(usage or {}), **incoming}
        choices = public_choices(event.get('choices', []))
        if started is not None and ttft is None and metrics.has_fragment(choices):
            ttft = metrics.elapsed(started)
        for choice in choices:
            delta = choice['delta']
            for field, output in [('content', content), ('reasoning_content', reasoning), ('refusal', refusal)]:
                value = delta.get(field)
                if value is not None:
                    text_chars += len(value)
                    output.append(value)
            for part in delta.get('tool_calls') or []:
                tool = tools.setdefault(part['index'], {'id': '', 'type': 'function',
                                                        'function': {'name': [], 'arguments': []}})
                if part.get('id'):
                    tool['id'] = part['id']
                for key in ('name', 'arguments'):
                    fragment = part['function'].get(key) or ''
                    tool_chars += len(fragment)
                    tool['function'][key].append(fragment)
            if choice.get('finish_reason'):
                finish_reason = choice['finish_reason']
        if text_chars > 1024 * 1024 or tool_chars > 1024 * 1024:
            raise ValueError('Chat output exceeds supported limits')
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
    if not usage or usage.get('cost_currency') != 'CNY' or not finish_reason:
        raise AiendClientError('聊天费用或完成回执待核实', 'CHAT_RECEIPT_UNAVAILABLE', 502)
    cost = amount(usage['cost_rmb'])
    message: dict[str, Any] = {'role': 'assistant', 'content': ''.join(content) if content else None}
    if reasoning:
        message['reasoning_content'] = ''.join(reasoning)
    if refusal:
        message['refusal'] = ''.join(refusal)
    if tools:
        for tool in tools.values():
            tool['function'] = {key: ''.join(parts) for key, parts in tool['function'].items()}
        if len(json.dumps(tools)) > 1024 * 1024:
            raise ValueError('Chat tool output exceeds supported limits')
        message['tool_calls'] = [tools[index] for index in sorted(tools)]
    completion = {'id': completion_id, 'object': 'chat.completion', 'created': int(task.created_at.timestamp()),
                  'choices': [{'index': 0, 'message': message, 'finish_reason': finish_reason}],
                  'usage': public_usage(usage), 'hispeed_stream_complete': publishing, 'hispeed_stream_events': count}
    if started is not None:
        metrics.emit("stream", "chat", "ok", ttft_ms=ttft, elapsed_ms=metrics.elapsed(started),
                     completion_tokens=completion["usage"].get("completion_tokens"))
    # Retain only counters in the settlement receipt, independently of text retention.
    counters = {name: completion["usage"][name] for name in ("prompt_tokens", "completion_tokens", "total_tokens")
                if type(completion["usage"].get(name)) is int and completion["usage"][name] >= 0}
    return {'provider_task_id': 'sync-' + number(task), 'state': 'completed',
            'result': {'provider_name': 'open_media_v1', 'model': connection.upstream_model,
                       'content': json.dumps(completion, ensure_ascii=False),
                       'usage': {'provider_cost_cny': str(cost), 'generation_calls': 1, **counters},
                       'provider_metadata': {'category': 'chat', 'request_id': request_id}}}
