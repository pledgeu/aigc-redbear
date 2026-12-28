"""Customer Keys exercise the compatibility facade and the same native paid tasks."""
import asyncio
import base64
from datetime import timedelta
from io import BytesIO
from types import SimpleNamespace
from threading import Event
from urllib.parse import urlsplit

from django.utils import timezone
from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask
from jsonschema import Draft202012Validator
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain, publish
from applications.hidata_backend.hidata_common_backend.tests.test_open_upload_tickets import direct_upload
from applications.hidata_backend.hidata_common_backend.src.controller import open_compat_controller as api
from applications.hidata_backend.hidata_common_backend.src.service import open_compat_service as service
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenGeneration
from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import OpenWebhookConfig
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction

BASE = service.PREFIX


@pytest.fixture
def compat(environment):
    app = FastAPI()
    app.include_router(api.router)
    _, key = make_app(environment, "compatibility-customer")
    with TestClient(app) as client:
        yield environment, client, key


def submit(client, key, **options):
    return client.post(BASE + "/hispeed/image-v1", json={"prompt": "original image", **options},
        headers={**auth(key), "Idempotency-Key": "compat-one-order"})


def finish(env, task_id, monkeypatch):
    content = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    task = GenerateTask.objects.get(task_id=task_id)
    task.status, task.finished_at, task.cost_point = "success", timezone.now(), 7
    task.save(update_fields=["status", "finished_at", "cost_point"])
    output = File.objects.create(user=env.user, file_name="fixture.gif", file_type="image", file_ext=".gif",
        file_size=len(content), mime_type="image/gif", status=1,
        storage_path=f'hidata_ai/users/{env.user.pk}/images/{"a"*32}.gif')
    GenerateTaskOutput.objects.create(user=env.user, task=task, file=output, output_type="image")
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    class Body(BytesIO):
        def iter_bytes(self):
            yield self.read()
    monkeypatch.setattr(oss_client, 'get_object', lambda request: SimpleNamespace(body=Body(content)))
    return content, output


def test_discovery_price_and_compat_submit_share_native_task_and_charge(compat):
    env, client, key = compat
    models = client.get(BASE + "/models", headers=auth(key))
    assert models.status_code == 200
    assert models.json()["data"][0]["model_id"] == "hispeed/image-v1"
    assert "prompt" in models.json()["data"][0]["api_schema"]["api_schemas"][0]["request_schema"]["required"]
    quote = client.post(BASE + "/model/price", json={"model_id": "hispeed/image-v1", "input": {"prompt": "original image"}}, headers=auth(key))
    assert quote.status_code == 200 and quote.json()["data"]["quoted_points"] == 7
    assert quote.json()["data"]["currency"] == "POINTS"
    assert client.post(BASE + "/model/price", json={"model_id": "image-v1"}, headers=auth(key)).status_code == 422
    first = submit(client, key)
    assert first.status_code == 200 and first.json()["code"] == 200, first.text
    task = first.json()["data"]
    assert task["status"] == "created"
    assert client.get(task["urls"]["get"], headers=auth(key)).json()["data"]["id"] == task["id"]
    assert env.external.get('/api/open/v1/generations/'+task['id'], headers=auth(key)).json()['task_id'] == task['id']
    assert submit(client, key).json()["data"]["id"] == task["id"]
    assert PointTransaction.objects.count() == OpenGeneration.objects.count() == GenerateTask.objects.count() == 1
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (43, 7)
    assert submit(client, key, enable_base64_output=True).status_code == 409
    env.connection.enabled = False
    env.connection.save(update_fields=['enabled'])
    assert submit(client, key).json()['data']['id'] == task['id']
    assert client.post(BASE+'/hispeed/../bad', json={'prompt':'p'}, headers=auth(key)).status_code == 404


def test_sync_wait_expires_with_same_recoverable_id_and_no_refund(compat, monkeypatch):
    env, client, key = compat
    monkeypatch.setenv('HISPEED_COMPAT_SYNC_WAIT_SECONDS', '0')
    response = submit(client, key, enable_sync_mode=True)
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['code'] == 5004 and data['status'] == 'created'
    assert submit(client, key, enable_sync_mode=True).json()['data']['id'] == data['id']
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 1
    env.wallet.refresh_from_db()
    assert env.wallet.frozen_balance == 7


def test_sync_wait_returns_task_that_finishes_during_same_request(compat, monkeypatch):
    env, client, key = compat
    monkeypatch.setenv('HISPEED_COMPAT_SYNC_WAIT_SECONDS', '1')
    async def unnecessary_sleep(*args):
        raise AssertionError('An already completed task should return without a polling delay')
    monkeypatch.setattr(api, 'asyncio', SimpleNamespace(wait_for=asyncio.wait_for, sleep=unnecessary_sleep))
    original = service.get
    def completed(caller, task_id):
        result, options = original(caller, task_id)
        return {**result, 'status': 'succeeded', 'finished_at': timezone.now()}, options
    monkeypatch.setattr(service, 'get', completed)
    response = submit(client, key, enable_sync_mode=True)
    assert response.json()['data']['status'] == 'completed'
    assert 'code' not in response.json()['data']
    assert GenerateTask.objects.count() == 1


def test_signed_output_links_are_scoped_expiring_and_revoked_with_key(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key).json()['data']
    content, output = finish(env, data['id'], monkeypatch)
    result = client.get(data['urls']['get'], headers=auth(key))
    url = result.json()['data']['outputs'][0]
    assert urlsplit(url).query.startswith('token=') and key['secret'] not in url
    assert client.get(url).content == content
    assert client.get(url.replace(f'/{output.pk}?token=', f'/{output.pk+1}?token=')).status_code == 404
    _, another = make_app(env, 'other')
    assert client.get(data['urls']['get'], headers=auth(another)).status_code == 404
    monkeypatch.setattr(service, 'MEDIA_TTL_SECONDS', -1)
    assert client.get(url).status_code == 404
    monkeypatch.setattr(service, 'MEDIA_TTL_SECONDS', 300)
    path = '/api/developers/applications/'+str(OpenGeneration.objects.get().application_id)
    assert env.client.post(path+'/keys/'+key['id']+'/revoke').status_code == 200
    assert client.get(url).status_code == 401


def test_base64_output_is_bounded_and_rate_limited_per_task(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key, enable_base64_output=True).json()['data']
    content, _ = finish(env, data['id'], monkeypatch)
    for _ in range(5):
        result = client.get(data['urls']['get'], headers=auth(key))
        assert result.status_code == 200, result.text
        assert base64.b64decode(result.json()['data']['outputs'][0]) == content
    limited = client.get(data['urls']['get'], headers=auth(key))
    assert limited.status_code == 429 and int(limited.headers['Retry-After']) > 0
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 1


def test_base64_falls_back_to_url_for_size_and_age_limits(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key, enable_base64_output=True).json()['data']
    finish(env, data['id'], monkeypatch)
    monkeypatch.setattr(service, 'MAX_BASE64_FILE_BYTES', 1)
    response = client.get(data['urls']['get'], headers=auth(key))
    assert response.json()['data']['outputs'][0].startswith('http://testserver/')
    GenerateTask.objects.filter(task_id=data['id']).update(finished_at=timezone.now()-timedelta(days=2))
    response = client.get(data['urls']['get'], headers=auth(key))
    assert response.json()['data']['outputs'][0].startswith('http://testserver/')
    assert OpenGeneration.objects.get().snapshot['compat_base64'].get('count', 0) == 0


def test_base64_storage_failure_returns_url_and_releases_conversion(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key, enable_base64_output=True).json()['data']
    finish(env, data['id'], monkeypatch)
    from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
    class BrokenBody(BytesIO):
        def iter_bytes(self):
            raise OSError('private storage diagnostic')
            yield b''
        def close(self):
            raise OSError('private cleanup diagnostic')
    monkeypatch.setattr(oss_client, 'get_object', lambda request: SimpleNamespace(body=BrokenBody()))
    response = client.get(data['urls']['get'], headers=auth(key))
    assert response.status_code == 200, response.text
    assert response.json()['data']['outputs'][0].startswith('http://testserver/')
    assert 'private storage' not in response.text
    state = OpenGeneration.objects.get().snapshot['compat_base64']
    assert 'lease' not in state and state.get('count', 0) == 0


def test_base64_release_failure_does_not_exhaust_process_slots(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key, enable_base64_output=True).json()['data']
    finish(env, data['id'], monkeypatch)
    original = service._release_conversion
    def failing_release(*args):
        original(*args)
        raise OSError('simulated post-release database failure')
    monkeypatch.setattr(service, '_release_conversion', failing_release)
    for _ in range(3):
        response = client.get(data['urls']['get'], headers=auth(key))
        assert response.status_code == 500, response.text


def test_base64_multiple_outputs_preserve_order_with_aggregate_budget(compat, monkeypatch):
    env, client, key = compat
    data = submit(client, key, enable_base64_output=True).json()['data']
    content, _ = finish(env, data['id'], monkeypatch)
    second = File.objects.create(user=env.user, file_name='second.gif', file_type='image', file_ext='.gif',
        file_size=len(content), mime_type='image/gif', status=1,
        storage_path=f'hidata_ai/users/{env.user.pk}/images/{"c"*32}.gif')
    GenerateTaskOutput.objects.create(user=env.user, task=GenerateTask.objects.get(task_id=data['id']), file=second, output_type='image')
    monkeypatch.setattr(service, 'MAX_BASE64_TOTAL_BYTES', len(content))
    result = client.get(data['urls']['get'], headers=auth(key))
    assert result.status_code == 200, result.text
    outputs = result.json()['data']['outputs']
    assert len(outputs) == 2 and base64.b64decode(outputs[0]) == content
    assert f'/{second.pk}?token=' in outputs[1]
    assert OpenGeneration.objects.get().snapshot['compat_base64']['count'] == 1


def test_cancelled_base64_download_closes_resource_acquired_in_thread(monkeypatch):
    entered, release = Event(), Event()
    closed = []
    response = StreamingResponse(iter([b'abc']), headers={'Content-Length':'3'},
        background=BackgroundTask(lambda: closed.append(True)))
    def delayed_download(*args):
        entered.set()
        assert release.wait(3)
        return response
    monkeypatch.setattr(service, '_download', delayed_download)
    async def exercise():
        conversion = asyncio.create_task(service._encode_output(None, 'task', 1, 10))
        assert await asyncio.to_thread(entered.wait, 3)
        conversion.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await conversion
    asyncio.run(exercise())
    assert closed == [True]


def test_cancelled_base64_claim_releases_task_lease_and_process_slot(monkeypatch):
    entered, release = Event(), Event()
    claimed, cleared = [], []
    def delayed_claim(*args):
        entered.set()
        assert release.wait(3)
        claimed.append('lease')
        return 'lease'
    monkeypatch.setattr(service, '_claim_conversion', delayed_claim)
    monkeypatch.setattr(service, '_release_conversion', lambda *args: cleared.append(args[-2:]))
    task = {'task_id':'task', 'outputs':[], 'status':'succeeded', 'finished_at':timezone.now()}
    async def exercise():
        conversion = asyncio.create_task(service.prediction(None, task, {'enable_base64_output':True}, 'http://testserver'))
        assert await asyncio.to_thread(entered.wait, 3)
        conversion.cancel()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await conversion
    asyncio.run(exercise())
    assert claimed == ['lease'] and cleared == [('lease', False)]
    assert service._encoding_slots.acquire(blocking=False)
    service._encoding_slots.release()


def test_cancelled_partial_base64_batch_does_not_consume_success_quota(monkeypatch):
    cleared = []
    monkeypatch.setattr(service, 'media_ticket', lambda *args: 'opaque')
    monkeypatch.setattr(service, '_claim_conversion', lambda *args: 'lease')
    monkeypatch.setattr(service, '_release_conversion', lambda *args: cleared.append(args[-1]))
    async def exercise():
        second_output = asyncio.Event()
        async def encode(caller, task_id, file_id, remaining):
            if file_id == 1:
                return 'YQ==', 1
            second_output.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(service, '_encode_output', encode)
        task = {'task_id':'task', 'outputs':[{'file_id':1}, {'file_id':2}],
                'status':'succeeded', 'finished_at':timezone.now()}
        conversion = asyncio.create_task(service.prediction(None, task, {'enable_base64_output':True}, 'http://testserver'))
        await second_output.wait()
        conversion.cancel()
        with pytest.raises(asyncio.CancelledError):
            await conversion
    asyncio.run(exercise())
    assert cleared == [False]


def test_sync_base64_response_is_excluded_from_polling_quota(compat, monkeypatch):
    env, client, key = compat
    monkeypatch.setenv('HISPEED_COMPAT_SYNC_WAIT_SECONDS', '0')
    data = submit(client, key, enable_sync_mode=True, enable_base64_output=True).json()['data']
    content, _ = finish(env, data['id'], monkeypatch)
    for _ in range(6):
        response = submit(client, key, enable_sync_mode=True, enable_base64_output=True)
        assert response.status_code == 200, response.text
        assert base64.b64decode(response.json()['data']['outputs'][0]) == content
    assert OpenGeneration.objects.get().snapshot['compat_base64'].get('count', 0) == 0
    assert client.get(data['urls']['get'], headers=auth(key)).status_code == 200
    assert OpenGeneration.objects.get().snapshot['compat_base64']['count'] == 1


def test_webhook_conflicts_are_rejected_before_paid_task_creation(compat):
    env, client, key = compat
    app_id = service.native.authenticate(key['secret']).app_id
    OpenWebhookConfig.objects.create(application_id=app_id, version=1, enabled=True,
        url='https://example.test/webhook', encrypted_key='fixture')
    assert submit(client, key, enable_sync_mode=True).status_code == 422
    assert submit(client, key, enable_base64_output=True).status_code == 422
    assert client.post(BASE+'/image-v1?standard_webhook=https://example.test', json={'prompt':'p'}, headers=auth(key)).status_code == 422
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 0


def test_request_logs_redact_signed_capabilities_and_preserve_filters():
    from applications.shared.observability.request_logging import safe_query
    text = safe_query('model=music&token=private-one&%74oken=private-two&Sig=private-three&limit=20')
    assert 'private-' not in text
    assert 'model=music' in text and 'limit=20' in text


def test_openapi_describes_compatibility_and_resource_policy_boundaries(compat):
    _, client, _ = compat
    response = client.get(BASE+'/openapi.json')
    assert response.status_code == 200, response.text
    spec = response.json()
    description = spec['info']['description']
    for phrase in ('POINTS, not USD', 'requires an input object', 'webhook/standard_webhook is unsupported',
                   'five successful polling conversions', 'Additional HiSpeed resource policies', 'aggregate raw bytes 64 MiB'):
        assert phrase in description
    assert BASE+'/media/uploads' in spec['paths']


def test_discovery_keeps_full_parameter_schema_separate_from_flat_form(compat, monkeypatch):
    _, client, key = compat
    parameter_schema = {'type':'object', 'properties': {
        'mode': {'type':'string', 'enum':['fast','quality']}, 'seed':{'type':'integer'}, 'duration':{'type':'integer'},
        'settings':{'type':'object', 'properties':{'weight':{'type':'number'}}, 'additionalProperties':False}},
        'required':['mode'], 'maxProperties':3, 'additionalProperties':False,
        'oneOf':[
            {'properties':{'mode':{'const':'fast'}, 'seed':{}, 'settings':{}}, 'required':['seed'], 'additionalProperties':False},
            {'properties':{'mode':{'const':'quality'}, 'duration':{}, 'settings':{}}, 'required':['duration'], 'additionalProperties':False}]}
    monkeypatch.setattr(service.native, 'models', lambda user: {'items':[{
        'id':'complex-model', 'name':'Complex', 'task_type':'text_to_video', 'description':'', 'model_version':3,
        'parameters':parameter_schema['properties'], 'input_schema':parameter_schema, 'defaults':{}, 'file_inputs':{}}]})
    model = client.get(BASE+'/models', headers=auth(key)).json()['data'][0]
    assert model['input_schema'] == parameter_schema and model['model_version'] == 3
    form = model['api_schema']['api_schemas'][0]['request_schema']
    body = {'prompt':'cloud', 'mode':'fast', 'seed':1, 'enable_sync_mode':True, 'enable_base64_output':True, 'max_points':10}
    assert Draft202012Validator(form).is_valid(body)
    assert not Draft202012Validator(parameter_schema).is_valid(body)
    assert Draft202012Validator(parameter_schema).is_valid({'mode':'fast', 'seed':1})
    assert not Draft202012Validator(parameter_schema).is_valid({'mode':'fast', 'duration':1})
    assert 'input_schema after defaults' in form['x-hispeed-schema-scope']
    assert not Draft202012Validator(form).is_valid({**body, 'settings':{'unexpected':1}})


def test_legacy_reserved_parameters_require_native_protocol(compat, monkeypatch):
    _, client, key = compat
    row = {'id':'legacy-model', 'name':'Legacy', 'task_type':'text_to_image', 'description':'',
           'parameters':{'enable_sync_mode':{'type':'string'}}, 'defaults':{}, 'file_inputs':{}}
    monkeypatch.setattr(service.native, 'models', lambda user: {'items':[row]})
    monkeypatch.setattr(service.native, 'model', lambda user, name: row)
    model = client.get(BASE+'/models', headers=auth(key)).json()['data'][0]
    assert model['compatibility']['available'] is False
    assert model['api_schema']['api_schemas'] == []
    response = client.post(BASE+'/hispeed/legacy-model', json={'prompt':'p'}, headers=auth(key))
    assert response.status_code == 422 and response.json()['error']['code'] == 'native_protocol_required'
    assert GenerateTask.objects.count() == 0


def test_compat_upload_urls_are_absolute_and_storage_headers_are_preserved(compat, monkeypatch):
    _, client, key = compat
    from applications.hidata_backend.hidata_common_backend.src.service import open_upload_service as upload
    received = []
    def create(caller, filename, size, content_type):
        received.append((filename, size, content_type))
        return {'file_id': 17, 'download_url': '/api/open/v1/files/17/content?token=opaque',
                'complete_url': '/api/open/v1/files/uploads/17/complete',
                'upload': {'method': 'PUT', 'url': 'https://storage.test/opaque', 'headers': {'If-None-Match': '*'}}}
    monkeypatch.setattr(upload, 'create_upload', create)
    response = client.post(BASE+'/media/uploads', json={'filename':'frame.png','size':123,'content_type':'image/png'}, headers=auth(key))
    assert response.status_code == 200, response.text
    data = response.json()['data']
    assert data['download_url'] == 'http://testserver/api/open/v1/files/17/content?token=opaque'
    assert data['upload']['url'] == 'https://storage.test/opaque'
    assert data['upload']['headers'] == {'If-None-Match':'*'}
    assert received == [('frame.png', 123, 'image/png')]


def test_image_url_is_resolved_to_owned_file_before_native_generation(chain, monkeypatch):
    env, manager, _, _, _ = chain
    publish(manager, 'image_to_video')
    path, key = make_app(env, 'compat-video')
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile
    source = File.objects.create(user=env.user, file_name='frame.png', original_name='frame.png', file_type='image',
        mime_type='image/png', file_ext='.png', file_size=4, status=1, storage_type='oss',
        storage_path=f'hidata_ai/users/{env.user.pk}/images/{"b"*32}.png', metadata={'source':'open_platform'})
    OpenApplicationFile.objects.create(file=source, application_id=path.split('/')[-1])
    from applications.hidata_backend.hidata_common_backend.src.service import open_upload_service as upload
    resolved = []
    def resolve(caller, url):
        resolved.append(url)
        return source.pk
    monkeypatch.setattr(upload, 'resolve_input_url', resolve)
    app = FastAPI()
    app.include_router(api.router)
    with TestClient(app) as client:
        response = client.post(BASE+'/hispeed/media-v1', json={'prompt':'moving scene', 'image':'http://testserver/upload?token=safe'},
            headers={**auth(key), 'Idempotency-Key':'compat-video-request'})
    assert response.status_code == 200, response.text
    link = OpenGeneration.objects.get(task__task_id=response.json()['data']['id'])
    assert link.snapshot['input_files'] == [{'file_id':source.pk, 'role':'first_frame'}]
    assert resolved == ['http://testserver/upload?token=safe']


def test_compat_direct_upload_auto_finalizes_verified_input_before_submission(chain, direct_upload):
    env, manager, _, _, _ = chain
    upload_env, objects, signed = direct_upload
    assert upload_env is env
    publish(manager, 'image_to_video')
    _, key = make_app(env, 'compat-direct-upload')
    env.external.app.include_router(api.router)
    content = base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7')
    response = env.external.post(BASE+'/media/uploads', json={'filename':'frame.gif', 'size':len(content), 'content_type':'image/gif'},
        headers=auth(key))
    assert response.status_code == 200, response.text
    ticket = response.json()['data']
    record = File.objects.get(pk=ticket['file_id'])
    assert record.status == 0 and signed[0].forbid_overwrite is True
    objects[record.storage_path] = content
    body = {'prompt':'moving scene', 'image':ticket['download_url']}
    headers = {**auth(key), 'Idempotency-Key':'compat-upload-generation'}
    generated = env.external.post(BASE+'/hispeed/media-v1', json=body, headers=headers)
    assert generated.status_code == 200, generated.text
    record.refresh_from_db()
    assert record.status == 1 and record.checksum
    link = OpenGeneration.objects.get(task__task_id=generated.json()['data']['id'])
    assert link.snapshot['input_files'] == [{'file_id':record.pk, 'role':'first_frame'}]
    # The accepted request remains recoverable after the short-lived input URL expires.
    record.metadata['direct_upload']['expires_at'] = 0
    record.save(update_fields=['metadata'])
    replay = env.external.post(BASE+'/hispeed/media-v1', json=body, headers=headers)
    assert replay.status_code == 200 and replay.json()['data']['id'] == generated.json()['data']['id']


def test_official_sdk_path_layout_and_old_layout_share_one_paid_task(compat, monkeypatch):
    env, client, key = compat
    paths = [BASE, service.SDK_PREFIX]
    for prefix in paths:
        models = client.get(prefix + '/models', headers=auth(key))
        assert models.status_code == 200, models.text
        entry = models.json()['data'][0]['api_schema']['api_schemas'][0]
        assert entry['api_path'] == prefix + '/hispeed/image-v1'
    body = {'prompt': 'A cup'}
    accepted = [client.post(prefix + '/hispeed/image-v1', json=body,
                headers={**auth(key), 'Idempotency-Key': 'sdk-layout-replay'}) for prefix in paths]
    ids = [r.json()['data']['id'] for r in accepted]
    assert len(set(ids)) == 1
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 1
    content, _ = finish(env, ids[0], monkeypatch)
    for prefix, response in zip(paths, accepted):
        url = response.json()['data']['urls']['get']
        assert prefix + '/predictions/' in url
        result = client.get(url, headers=auth(key))
        assert result.json()['data']['status'] == 'completed'
        output = result.json()['data']['outputs'][0]
        assert prefix + '/media/' in output
        assert client.get(output).content == content


def test_sync_wait_budget_includes_authentication_and_creation(compat, monkeypatch):
    _, client, key = compat
    clock = [100.]
    monkeypatch.setattr(api, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setenv('HISPEED_COMPAT_SYNC_WAIT_SECONDS', '20')
    original = service.create
    def slow_create(*args):
        result = original(*args)
        clock[0] += 21
        return result
    monkeypatch.setattr(service, 'create', slow_create)
    def unexpected_poll(*args):
        raise AssertionError('Creation consumed the sync wait budget')
    monkeypatch.setattr(service, 'get', unexpected_poll)
    response = submit(client, key, enable_sync_mode=True)
    assert response.status_code == 200
    assert response.json()['data']['code'] == 5004
    assert response.json()['data']['id']
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 1


def test_native_catalog_declares_protocol_specific_configuration(compat):
    env, _, key = compat
    catalog = env.external.get('/api/open/v1/models', headers=auth(key)).json()
    metadata = catalog['items'][0]['protocols']
    assert metadata['openai_images']['available']
    assert metadata['wavespeed']['sdk_base_path'] == '/api/compat/wavespeed'
    assert metadata['wavespeed']['model'] == 'hispeed/image-v1'
    single = env.external.get('/api/open/v1/models/image-v1', headers=auth(key))
    assert single.status_code == 200
    assert single.json()['object'] == 'model'
    assert single.json()['owned_by'] == 'hispeed'
    assert isinstance(single.json()['created'], int)
    assert single.json()['defaults'] == catalog['items'][0]['defaults']


def test_submission_result_failure_preserves_accepted_task_for_recovery(compat, monkeypatch):
    _, client, key = compat
    async def unavailable(*args, **kwargs):
        raise service.native.OpenError(503, 'storage_unavailable', '结果暂不可读取')
    monkeypatch.setattr(service, 'prediction', unavailable)
    response = submit(client, key)
    assert response.status_code == 503
    data = response.json()['data']
    assert data['id'] and data['urls']['get'].endswith('/predictions/' + data['id'] + '/result')
    assert response.headers['x-should-retry'] == 'false'
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 1
    replay = submit(client, key)
    assert replay.json()['data']['id'] == data['id']
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == 1
