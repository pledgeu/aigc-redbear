"""Paid chat uses the original task and settles only with a complete cost receipt."""
import json
import socket
ORIGINAL_SOCKET_CONNECT = socket.socket.connect
from types import SimpleNamespace

import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import REAL_QUOTE, tick
from applications.hidata_backend.shared.providers.open_runtime_protocol import compile_card
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel, AiProvider
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.service import open_chat_events, open_runtime_service
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import aiend_client, AiendClientError

REAL_SETTLEMENT = PricingService.calculate_settlement
PATH = '/api/open/v1/chat/completions'


@pytest.fixture
def chat_env(environment, monkeypatch):
    env = environment
    provider = AiProvider.objects.create(code='open_media_v1', name='Runtime')
    model = AiModel.objects.create(code='openmedia-chat-fixture', name='Chat', provider=provider, model_type='text',
        input_types=['text'], output_types=['text'], pricing_config={'version': 1, 'enabled': True, 'currency': 'CNY',
        'quote_rule': {'strategy': 'fixed', 'price': '0.03'}, 'settlement_rule': {'strategy': 'fixed', 'price': '0.03'}})
    catalog = compile_card({'name': 'chat-fixture', 'type': 'chat', 'param_schema': {}})
    conn = OpenMediaConnection.objects.create(label='Chat', protocol='token6688_runtime_v1', task_type='text_to_text',
        base_url='https://supplier.example.test', upstream_model='chat-fixture', secret_ref='HIDATA_OPEN_MEDIA_KEY_TEST',
        catalog=catalog, parameter_map=catalog["parameter_map"])
    OpenModelPublication.objects.create(public_id='chat-fixture', model=model, display_name='Chat',
        task_type='text_to_text', enabled=True, open_media_connection_id=conn.id,
        input_schema=catalog['input_schema'], defaults=catalog['defaults'])
    open_runtime_service.runtime_connection.cache_clear()
    from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
    monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema(
        point_value_cny='0.01', target_margin_rate='0', usd_cny_rate='7'))
    monkeypatch.setattr('applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service.commercial_context',
                        lambda **kwargs: (kwargs['pricing_config'], {}))
    monkeypatch.setattr(PricingService, 'calculate_quote', staticmethod(REAL_QUOTE))
    monkeypatch.setattr(PricingService, 'calculate_settlement', staticmethod(REAL_SETTLEMENT))
    monkeypatch.setattr(generation.AssetService, 'create_task_assets', lambda _: None)
    monkeypatch.setattr(generation.celery_client, 'publish_generation_task', lambda **_: None)
    monkeypatch.setattr(aiend_client, 'open_media', lambda action, payload: {'effective_total_rmb': '0.03'})
    frames = {}
    def publish(task_id, payload, *, total_bytes, event_count):
        frames.setdefault(task_id, []).append(payload)
        return total_bytes + len(json.dumps(payload)), event_count + 1
    monkeypatch.setattr(open_chat_events, 'publish', publish)
    monkeypatch.setattr(open_chat_events, 'read', lambda task_id, offset: frames.get(task_id, [])[offset:offset+100])
    calls = []
    def upstream(connection, payload, identity):
        calls.append(payload)
        yield {'choices': [{'index': 0, 'delta': {'content': 'Hello '}, 'finish_reason': None}]}
        assert frames[identity][-1]['choices'][0]['delta']['content'] == 'Hello '
        yield {'choices': [{'index': 0, 'delta': {'content': 'world'}, 'finish_reason': 'stop'}],
               'usage': {'prompt_tokens': 4, 'completion_tokens': 2, 'total_tokens': 6}}
        yield {'choices': [], 'usage': {'cost_rmb': '0.006', 'cost_currency': 'CNY', 'balance_rmb': 'private'}}
    monkeypatch.setattr(aiend_client, 'stream_chat', upstream)
    path, key = make_app(env, 'chat-customer')
    yield env, key, calls, frames
    open_runtime_service.runtime_connection.cache_clear()


def request_body(**updates):
    return {'model': 'chat-fixture', 'messages': [
        {'role': 'system', 'content': 'Answer briefly'},
        {'role': 'user', 'content': 'Hello'}], 'max_tokens': 32, **updates}


def test_redis_and_sse_codecs_preserve_existing_json_events(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.controller.open_chat_controller import frame

    payload = {'choices': [{'index': 0, 'delta': {'content': '字🙂\n\r"\\\t', 'tool_calls': [
        {'index': 1, 'function': {'arguments': '{"city":"上海"}'}}]}, 'finish_reason': None}]}
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))

    def lrange(key, start, end):
        assert (key, start, end) == ('open-chat-events:GTtest', 100, 199)
        return [encoded, encoded.encode()]

    monkeypatch.setattr(open_chat_events, 'redis_util',
                        SimpleNamespace(client=SimpleNamespace(lrange=lrange), namespaced_key=str))
    assert open_chat_events.read('GTtest', 100) == [payload, payload]
    assert frame(payload) == 'data: ' + encoded + '\n\n'


def test_official_sdk_sync_result_and_idempotent_replay_share_one_settlement(chat_env, monkeypatch):
    from openai import OpenAI
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service
    env, key, calls, frames = chat_env
    original = open_chat_service.get
    def progress(caller, task_id):
        task = GenerateTask.objects.get(task_id=task_id)
        if task.status != 'success':
            tick(task)
        return original(caller, task_id)
    monkeypatch.setattr(open_chat_service, 'get', progress)
    client = OpenAI(api_key=key['secret'], base_url='http://testserver/api/open/v1', http_client=env.external)
    result = client.chat.completions.create(model='chat-fixture', messages=request_body()['messages'],
        max_tokens=32, extra_headers={'Idempotency-Key': 'one-chat-request'})
    assert result.choices[0].message.content == 'Hello world'
    assert result.usage.total_tokens == 6
    assert 'private' not in result.model_dump_json() and 'cost_rmb' not in result.model_dump_json()
    assert calls[0]['messages'] == request_body()['messages']
    assert len(calls) == 1
    response = env.external.post(PATH, json=request_body(stream=True, stream_options={'include_usage': True}),
        headers={**auth(key), 'Idempotency-Key': 'one-chat-request'})
    assert response.status_code == 200
    assert '"content":"Hello "' in response.text and '[DONE]' in response.text
    assert 'private' not in response.text and 'cost_rmb' not in response.text
    assert len(calls) == 1
    task = GenerateTask.objects.get()
    assert task.status == 'success' and task.cost_point == 1
    assert PointTransaction.objects.filter(transaction_type='task_cost').count() == 1


def test_crash_on_first_chat_receipt_write_recovers_result_without_poll_or_repost(chat_env, monkeypatch):
    from datetime import timedelta
    from django.utils import timezone
    from applications.hidata_backend.hidata_common_backend.src.service.open_chat_service import create, ChatRequest
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate

    class WorkerLost(BaseException):
        pass

    _, key, calls, _ = chat_env
    create(authenticate(key['secret']), ChatRequest(**request_body()), 'chat-worker-lost')
    task = GenerateTask.objects.get()
    save = generation.GenerationMapper.save_provider_job

    def exit_after_first_id(pk, job, **kwargs):
        rows = save(pk, job, **kwargs)
        if job.get('provider_task_id'):
            raise WorkerLost()
        return rows

    with monkeypatch.context() as worker:
        worker.setattr(generation.GenerationMapper, 'save_provider_job', exit_after_first_id)
        with pytest.raises(WorkerLost):
            tick(task)
    task.refresh_from_db()
    job = task.result_summary['_provider_job']
    assert job['phase'] == 'completed' and job['provider_task_id'] == 'sync-' + task.task_id
    assert job['result']['usage']['provider_cost_cny'] == '0.006'
    GenerateTask.objects.filter(pk=task.pk).update(updated_at=timezone.now() - timedelta(days=1))
    for _ in range(2):
        generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.status == 'success' and task.cost_point == 1
    assert len(calls) == PointTransaction.objects.filter(transaction_type='task_cost').count() == 1


def test_old_chat_synthetic_id_without_receipt_goes_to_manual_reconciliation(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.open_chat_service import create, ChatRequest
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate

    env, key, calls, _ = chat_env
    create(authenticate(key['secret']), ChatRequest(**request_body()), 'chat-synthetic-id')
    task = GenerateTask.objects.get()
    task.provider_task_id = 'sync-' + task.task_id
    task.result_summary['_provider_job'].update(phase='polling', provider_task_id=task.provider_task_id)
    task.save(update_fields=['provider_task_id', 'result_summary'])
    monkeypatch.setattr(aiend_client, 'open_media', lambda *_: pytest.fail('synthetic ID must never be polled'))
    tick(task)
    tick(task)
    assert not calls and task.status == 'pending'
    assert task.result_summary['_provider_job']['reconciliation_manual_required'] is True
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == task.quoted_point > 0


def test_upstream_stream_loss_keeps_hold_and_never_submits_again(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.open_chat_service import create, ChatRequest, get
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate
    env, key, calls, _ = chat_env
    def broken(*args):
        calls.append('paid')
        yield {'choices': [{'index': 0, 'delta': {'content': 'Partial'}, 'finish_reason': None}]}
        raise AiendClientError('network lost', 'CHAT_STREAM_INCOMPLETE', 502)
    monkeypatch.setattr(aiend_client, 'stream_chat', broken)
    caller = authenticate(key['secret'])
    accepted = create(caller, ChatRequest(**request_body()), 'chat-stream-lost')
    task = GenerateTask.objects.get(task_id=accepted['task_id'])
    tick(task)
    tick(task)
    assert len(calls) == 1
    assert task.status == 'pending'
    assert get(caller, task.task_id)['reconciliation_required']
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance > 0
    assert create(caller, ChatRequest(**request_body()), 'chat-stream-lost')['task_id'] == task.task_id


def test_proven_rejection_refunds_without_generating_or_retaining_hold(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service.open_chat_service import create, ChatRequest
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate
    env, key, _, _ = chat_env
    def rejected(*args):
        raise AiendClientError('rejected', 'CHAT_REJECTED', 429, submission_rejected=True)
        yield
    monkeypatch.setattr(aiend_client, 'stream_chat', rejected)
    accepted = create(authenticate(key['secret']), ChatRequest(**request_body()), 'chat-proven-reject')
    task = GenerateTask.objects.get(task_id=accepted['task_id'])
    tick(task)
    assert task.status == 'failed'
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 0 and env.wallet.balance == 50


def test_chat_authentication_and_parameter_errors_create_no_task(chat_env):
    env, key, _, _ = chat_env
    assert env.external.post(PATH, json=request_body()).status_code == 401
    for update in ({'max_tokens': 9000}, {'messages': []}, {'n': 2}, {'base_url': 'https://evil.example'},
                   {'messages': [{'role': ['user'], 'content': 'Hello'}]},
                   {'messages': [{'role': 'user', 'content': '   '}]}):
        response = env.external.post(PATH, json=request_body(**update), headers=auth(key))
        assert response.status_code == 422, response.text
    assert not GenerateTask.objects.exists() and not PointTransaction.objects.exists()


@pytest.mark.parametrize('disconnect', [False, True])
def test_live_http_delivers_tokens_before_receipt_and_worker_settles_after_disconnect(chat_env, monkeypatch, disconnect):
    import socket
    import threading
    import time
    import httpx
    import uvicorn
    from django.db import connections
    from openai import OpenAI

    env, key, _, frames = chat_env
    release = threading.Event()
    completed = threading.Event()
    errors = []
    def upstream(connection, payload, identity):
        yield {'choices': [{'index': 0, 'delta': {'content': 'first token'}, 'finish_reason': None}]}
        if not release.wait(10):
            raise RuntimeError('Client did not observe the first token')
        yield {'choices': [{'index': 0, 'delta': {'content': ' final'}, 'finish_reason': 'stop'}]}
        yield {'choices': [], 'usage': {'prompt_tokens': 2, 'completion_tokens': 2, 'total_tokens': 4,
                                        'cost_rmb': '0.006', 'cost_currency': 'CNY'}}
    monkeypatch.setattr(aiend_client, 'stream_chat', upstream)
    started = []
    original_read = open_chat_events.read
    def worker():
        try:
            tick(GenerateTask.objects.get())
        except Exception as error:
            errors.append(error)
        finally:
            connections.close_all()
            completed.set()
    def read(task_id, offset):
        if not started:
            started.append(threading.Thread(target=worker, daemon=True))
            started[0].start()
        return original_read(task_id, offset)
    monkeypatch.setattr(open_chat_events, 'read', read)

    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    port = listener.getsockname()[1]
    listener.listen(8)
    # Only this test's local HTTP server is reachable through the offline guard.
    def connect(sock, address):
        if address != ('127.0.0.1', port):
            raise AssertionError('Unexpected test network destination')
        return ORIGINAL_SOCKET_CONNECT(sock, address)
    monkeypatch.setattr(socket.socket, 'connect', connect)
    server = uvicorn.Server(uvicorn.Config(env.external.app, log_level='error', lifespan='off'))
    runner = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    runner.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(.01)
        client = OpenAI(api_key=key['secret'], base_url=f'http://127.0.0.1:{port}/api/open/v1',
                        http_client=httpx.Client(trust_env=False, timeout=10), max_retries=0)
        stream = client.chat.completions.create(model='chat-fixture', messages=request_body()['messages'],
            max_tokens=32, stream=True, extra_headers={'Idempotency-Key': 'disconnect-one-chat'})
        found = False
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content == 'first token':
                assert not completed.is_set()
                found = True
                break
        assert found
        if not disconnect:
            # Read through idle keepalives after receiving the first SSE delta.
            timer = threading.Timer(.7, release.set)
            timer.start()
            assert any(chunk.choices and chunk.choices[0].delta.content == ' final' for chunk in stream)
            timer.join()
        stream.close()
        client.close()
        release.set()
        assert completed.wait(5)
        assert not errors
        task = GenerateTask.objects.get()
        assert task.status == 'success' and task.cost_point == 1
        assert PointTransaction.objects.filter(transaction_type='task_cost').count() == 1
    finally:
        release.set()
        server.should_exit = True
        runner.join(5)
        listener.close()


@pytest.mark.parametrize('resolution,cost,expected', [('refund', '0', 0), ('charge', '0.006', 1)])
def test_operator_reconciliation_is_audited_terminal_and_idempotent(chat_env, monkeypatch, resolution, cost, expected):
    from django.db import connections
    from applications.hidata_backend.hidata_common_backend.src.service.open_chat_service import create, ChatRequest
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate
    from applications.hidata_backend.hidata_common_backend.src.service.open_chat_reconciliation import resolve, Resolution, pending
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog
    env, key, _, _ = chat_env
    with connections['default'].schema_editor() as editor:
        editor.create_model(OperationLog)
    env.user.role = 'admin'
    env.user.save(update_fields=['role'])
    def broken(*args):
        raise AiendClientError('receipt missing', 'CHAT_STREAM_INCOMPLETE', 502)
        yield
    monkeypatch.setattr(aiend_client, 'stream_chat', broken)
    accepted = create(authenticate(key['secret']), ChatRequest(**request_body()), 'manual-chat-reconciliation')
    task = GenerateTask.objects.get(task_id=accepted['task_id'])
    tick(task)
    assert pending()[0]['task_id'] == task.task_id
    decision = Resolution(resolution=resolution, supplier_cost_cny=cost,
        receipt_id='confirmed-receipt-one', reason='Operator verified the supplier billing statement')
    result = resolve(env.user.pk, task.task_id, decision)
    assert result['status'] == 'failed' and result['charged_points'] == expected
    assert resolve(env.user.pk, task.task_id, decision) == result
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 0 and env.wallet.balance == 50 - expected
    assert OperationLog.objects.filter(action='open_platform.chat_reconcile').count() == 1
    assert pending() == []


def test_tool_call_fragments_and_text_parts_preserve_the_openai_contract(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service as service
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate
    env, key, calls, frames = chat_env
    def tools(connection, payload, identity):
        assert payload['messages'][0]['content'] == 'Use the weather tool'
        assert payload['tools'][0]['function']['name'] == 'weather'
        yield {'choices': [{'index': 0, 'delta': {'tool_calls': [{'index': 0, 'id': 'call_123',
            'type': 'function', 'function': {'name': 'weather', 'arguments': '{"city":'}}]}, 'finish_reason': None}]}
        yield {'choices': [{'index': 0, 'delta': {'tool_calls': [{'index': 0,
            'function': {'arguments': '"Shanghai"}'}}]}, 'finish_reason': 'tool_calls'}]}
        yield {'choices': [], 'usage': {'prompt_tokens': 12, 'completion_tokens': 10, 'total_tokens': 22,
            'cost_rmb': '0.006', 'cost_currency': 'CNY'}}
    monkeypatch.setattr(aiend_client, 'stream_chat', tools)
    caller=authenticate(key['secret'])
    body=service.ChatRequest(model='chat-fixture',messages=[{'role':'user','content':[
        {'type':'text','text':'Use the '},{'type':'text','text':'weather tool'}]}],tools=[{
            'type':'function','function':{'name':'weather','parameters':{'type':'object','properties':{}}}}])
    accepted=service.create(caller,body,'tool-chat-one-request');task=GenerateTask.objects.get();tick(task)
    result=service.completion(service.get(caller,accepted['task_id']))
    choice=result['choices'][0]
    assert choice['finish_reason']=='tool_calls'
    assert choice['message']['content'] is None
    assert choice['message']['tool_calls'][0]['function']=={'name':'weather','arguments':'{"city":"Shanghai"}'}
    assert task.status=='success' and task.cost_point==1


@pytest.mark.parametrize('delivery', ['full', 'tail_lost', 'evicted', 'publish_failure', 'read_failure', 'late_failure'])
def test_long_stream_replay_never_announces_truncated_success(chat_env, monkeypatch, delivery):
    from applications.hidata_backend.hidata_common_backend.src.controller import open_chat_controller as gateway
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service as service
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate

    env, key, calls, frames = chat_env
    identity = 'long-chat-' + delivery

    def upstream(connection, payload, request_id):
        calls.append(request_id)
        for i in range(347):
            yield {'choices': [{'index': 0, 'delta': {'content': str(i) + ',', 'supplier_debug': 'private'},
                                 'finish_reason': 'stop' if i == 346 else None, 'route': 'private'}]}
        yield {'choices': [], 'usage': {'prompt_tokens': 5, 'completion_tokens': 347, 'total_tokens': 352,
            'prompt_tokens_details': {'cached_tokens': 3, 'cost_rmb': 'private'},
            'completion_tokens_details': {'reasoning_tokens': 2, 'balance': 'private'},
            'cost_rmb': '0.006', 'cost_currency': 'CNY'}}

    monkeypatch.setattr(aiend_client, 'stream_chat', upstream)
    if delivery == 'publish_failure':
        original = open_chat_events.publish
        def fail_after_first(*args, **kwargs):
            if kwargs['event_count'] >= 2:
                raise ConnectionError()
            return original(*args, **kwargs)
        monkeypatch.setattr(open_chat_events, 'publish', fail_after_first)
    accepted = service.create(authenticate(key['secret']), service.ChatRequest(**request_body()), identity)
    task = GenerateTask.objects.get(task_id=accepted['task_id'])
    tick(task)
    if delivery == 'tail_lost':
        frames[task.task_id].pop()
    elif delivery == 'evicted':
        frames.clear()
    elif delivery in ('read_failure', 'late_failure'):
        original_read = open_chat_events.read

        def broken_read(task_id, offset):
            if delivery == 'read_failure' or offset:
                raise ConnectionError('transient cache failure')
            return original_read(task_id, offset)

        monkeypatch.setattr(open_chat_events, 'read', broken_read)
    dispatches = []
    worker = gateway.run_in_threadpool

    async def count_dispatches(fn, *args, **kwargs):
        if fn is not service.create:
            dispatches.append(fn)
        return await worker(fn, *args, **kwargs)

    monkeypatch.setattr(gateway, 'run_in_threadpool', count_dispatches)
    headers = {**auth(key), 'Idempotency-Key': identity}
    response = env.external.post(PATH, json=request_body(stream=True, stream_options={'include_usage': True}),
                                 headers=headers)
    assert response.status_code == 200
    if delivery == 'full':
        assert len(dispatches) == 4  # One worker per 100 authorized events, including the final short page.
    if delivery in ('tail_lost', 'publish_failure'):
        assert 'chat_stream_gap' in response.text and '[DONE]' not in response.text
    elif delivery == 'late_failure':
        assert 'chat_delivery_unavailable' in response.text and '[DONE]' not in response.text
        assert '346,' not in response.text
    else:
        assert response.text.count('[DONE]') == 1
        chunks = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith('data: {')]
        assert ''.join(choice['delta'].get('content', '') for event in chunks
                       for choice in event['choices']) == ''.join(str(i) + ',' for i in range(347))
        assert chunks[-1]['usage']['prompt_tokens_details'] == {'cached_tokens': 3}
        assert chunks[-1]['usage']['completion_tokens_details'] == {'reasoning_tokens': 2}
    sync = env.external.post(PATH, json=request_body(), headers=headers)
    assert sync.status_code == 200
    for body in (sync.text, response.text):
        assert 'private' not in body and 'hispeed_stream_' not in body
    assert len(calls) == 1
    assert PointTransaction.objects.filter(transaction_type='task_cost').count() == 1


@pytest.mark.parametrize('damage', ['other_task', 'unfinished', 'missing_message', 'not_an_object'])
@pytest.mark.parametrize('cached', [True, False])
def test_replay_rejects_invalid_or_unrelated_completion(chat_env, damage, cached):
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service as service
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate
    from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTaskOutput

    env, key, calls, frames = chat_env
    identity = 'receipt-replay-check'
    service.create(authenticate(key['secret']), service.ChatRequest(**request_body()), identity)
    tick(GenerateTask.objects.get())
    output = GenerateTaskOutput.objects.get()
    saved = json.loads(output.content)
    if damage == 'other_task':
        saved['id'] = 'chatcmpl-GTother'
    elif damage == 'unfinished':
        saved['choices'][0]['finish_reason'] = None
    elif damage == 'missing_message':
        saved['choices'][0]['message'] = {}
    elif damage == 'not_an_object':
        saved = []
    output.content = json.dumps(saved)
    output.save(update_fields=['content'])
    if not cached:
        frames.clear()
    headers = {**auth(key), 'Idempotency-Key': identity}
    conflict = env.external.post(PATH, json=request_body(stream=True, max_tokens=5), headers=headers)
    assert conflict.status_code == 409
    response = env.external.post(PATH, json=request_body(stream=True), headers=headers)
    assert 'chat_delivery_unavailable' in response.text
    assert 'Hello' not in response.text and '[DONE]' not in response.text
    sync = env.external.post(PATH, json=request_body(), headers=headers)
    assert sync.status_code == 502 and sync.json()['error']['code'] == 'chat_output_unavailable'
    assert 'Hello' not in sync.text
    assert len(calls) == GenerateTask.objects.count() == PointTransaction.objects.filter(transaction_type='task_cost').count() == 1


@pytest.mark.parametrize('outcome', ['hit', 'expired', 'failure'])
def test_revocation_during_event_read_stops_replay(chat_env, monkeypatch, outcome):
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service as service
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApiKey

    env, key, calls, _ = chat_env
    identity = 'revoke-during-replay'
    service.create(authenticate(key['secret']), service.ChatRequest(**request_body()), identity)
    tick(GenerateTask.objects.get())
    original_read = open_chat_events.read

    def read(*args):
        OpenApiKey.objects.filter(pk=key['id']).update(active=False)
        if outcome == 'failure':
            raise ConnectionError()
        return original_read(*args) if outcome == 'hit' else []

    monkeypatch.setattr(open_chat_events, 'read', read)
    headers = {**auth(key), 'Idempotency-Key': identity}
    response = env.external.post(PATH, json=request_body(stream=True), headers=headers)
    assert 'chat_delivery_unavailable' in response.text
    assert 'Hello' not in response.text and '[DONE]' not in response.text
    assert len(calls) == GenerateTask.objects.count() == PointTransaction.objects.filter(transaction_type='task_cost').count() == 1


def test_multiple_conflicting_chat_receipts_need_reconciliation(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_chat_service as service
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import authenticate

    env, key, calls, _ = chat_env
    def upstream(connection, payload, request_id):
        calls.append(request_id)
        yield {'choices': [{'index': 0, 'delta': {'content': 'answer'}, 'finish_reason': 'stop'}],
               'usage': {'cost_rmb': '0.006', 'cost_currency': 'CNY'}}
        yield {'usage': {'cost_rmb': '0.02', 'cost_currency': 'CNY'}}

    monkeypatch.setattr(aiend_client, 'stream_chat', upstream)
    caller = authenticate(key['secret'])
    accepted = service.create(caller, service.ChatRequest(**request_body()), 'conflicting-cost')
    task = GenerateTask.objects.get(task_id=accepted['task_id'])
    tick(task)
    assert service.get(caller, task.task_id)['reconciliation_required']
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance > 0 and len(calls) == 1
    hold = PointTransaction.objects.get(transaction_type='task_cost')
    assert hold.metadata['status'] == 'frozen' and hold.change_amount == -env.wallet.frozen_balance


def test_stream_deadline_stops_delivery_only(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.controller import open_chat_controller
    env, key, calls, _ = chat_env
    monkeypatch.setattr(open_chat_controller, 'STREAM_WAIT_SECONDS', 0)
    headers = {**auth(key), 'Idempotency-Key': 'deadline-is-not-cancel'}
    pending = env.external.post(PATH, json=request_body(stream=True), headers=headers)
    assert 'chat_pending' in pending.text and '[DONE]' not in pending.text
    task = GenerateTask.objects.get()
    assert task.task_id in pending.text and not calls
    tick(task)
    result = env.external.post(PATH, json=request_body(), headers=headers)
    assert result.status_code == 200 and len(calls) == 1
    assert PointTransaction.objects.get(transaction_type='task_cost').metadata['status'] == 'settled'


def test_chat_capability_checked_on_locked_publication_before_quote(chat_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as platform
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
    env, key, calls, _ = chat_env
    models = env.external.get('/api/open/v1/models', headers=auth(key)).json()
    by_id = {item['id']: item['protocols']['openai_chat'] for item in models['items']}
    assert by_id['chat-fixture']['available'] and by_id['chat-fixture']['stream']
    assert not by_id['image-v1']['available'] and not by_id['image-v1']['stream']
    original = platform._publication
    locks = []
    def observe(*args, **kwargs):
        locks.append(kwargs.get('lock'))
        return original(*args, **kwargs)
    monkeypatch.setattr(platform, '_publication', observe)
    response = env.external.post(PATH, json=request_body(model='image-v1'), headers=auth(key))
    assert response.status_code == 422 and response.json()['error']['code'] == 'chat_model_required'
    assert locks == [True]
    assert not OpenGeneration.objects.exists() and not calls and not PointTransaction.objects.exists()
