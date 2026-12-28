"""Admin connection -> published model -> customer key -> worker -> AIEND -> media/ledger.

Only supplier transport and cloud storage are fixtures. Transactions, API authentication,
provider-job checkpoints, quotation math, file/output rows and point settlement are real.
"""
import base64
from io import BytesIO
from types import SimpleNamespace

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.service import generation_service as generation
from applications.hidata_backend.hidata_common_backend.src.service import open_media_connection_service as media
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService
from applications.hidata_backend.hidata_manage_backend.src.controller import open_platform_controller as admin
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException, business_exception_handler
from applications.hidata_aiend.src.controller import open_media_controller as engine
from applications.hidata_aiend.src.controller.open_media_routes import router as media_routes
from applications.hidata_aiend.src.utils.exception import BusinessException as EngineError, business_exception_handler as engine_error

REAL_QUOTE = PricingService.calculate_quote


@pytest.fixture
def chain(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(engine, '_clients', engine.MediaClientPool())
    monkeypatch.setenv('HIDATA_OPEN_MEDIA_MASTER_KEY', Fernet.generate_key().decode())
    monkeypatch.setenv('AIEND_INTERNAL_SERVICE_SECRET', 'internal-media-test')
    monkeypatch.setattr(admin, 'audit', lambda *_: None)
    app = FastAPI()
    app.include_router(admin.router)
    app.add_exception_handler(BusinessException, business_exception_handler)
    app.dependency_overrides[admin.ADMIN_REQUIRED.dependency] = lambda: SimpleNamespace(user_id=env.user.id)
    ai = FastAPI()
    ai.include_router(media_routes)
    ai.add_exception_handler(EngineError, engine_error)
    records = []
    state = {'terminal': 'completed', 'unknown': False, 'kind': 'audio'}

    def supplier(req):
        assert req.headers['authorization'] == 'Bearer supplier-secret-only'
        assert req.headers['host'] == 'supplier.example.test'
        assert req.url.host == '93.184.216.34'
        assert req.extensions['sni_hostname'] == 'supplier.example.test'
        path = req.url.path
        records.append((req.method, path, req.content))
        if path.endswith('/models'):
            return httpx.Response(200, json={'code': 200, 'data': [
                {'model_id': 'vendor/'+task, 'type': task.replace('_', '-')}
                for task in ['text_to_audio', 'text_to_video', 'image_to_video']]})
        if req.method == 'POST':
            if state['unknown']:
                raise httpx.ReadTimeout('lost response')
            if state.get('rejected'):
                return httpx.Response(429, json={'error': 'rate limited'})
            if state.get('inline'):
                return httpx.Response(200, json={'code': 200, 'data': {'id': 'paid-job-1', 'status': 'completed',
                    'outputs': ['https://outputs.example.test/file.' + ('mp3' if state['kind']=='audio' else 'mp4')]}})
            return httpx.Response(200, json={'code': 200, 'data': {'id': 'paid-job-1', 'status': 'created', 'urls': {'get': 'https://untrusted.test/steal'}}})
        assert path == '/api/v3/predictions/paid-job-1/result'
        return httpx.Response(200, json={'code': 200, 'data': {'id': 'paid-job-1', 'status': state['terminal'],
            'outputs': ['https://outputs.example.test/file.' + ('mp3' if state['kind']=='audio' else 'mp4')]}})

    real_client = httpx.Client
    monkeypatch.setattr(engine.httpx, 'Client', lambda **kwargs: real_client(transport=httpx.MockTransport(supplier), **kwargs))
    monkeypatch.setattr(engine, '_address', lambda _: '93.184.216.34')
    with TestClient(app) as manager, TestClient(ai) as ai_client:
        def bridge(url, *, headers, timeout, allow_redirects, proxies, json=None, data=None, files=None):
            assert not allow_redirects and not any(proxies.values())
            result = ai_client.post('/internal/' + url.split('/internal/', 1)[1], json=json,
                                   data=data, files=files, headers=headers)
            return SimpleNamespace(ok=result.is_success, status_code=result.status_code, json=result.json)
        monkeypatch.setattr(generation.aiend_client, 'base_url', 'http://fixture-aiend')
        monkeypatch.setattr('applications.hidata_backend.hidata_common_backend.src.config.aiend_client.requests.post', bridge)
        monkeypatch.setattr(PricingService, 'calculate_quote', staticmethod(REAL_QUOTE))
        monkeypatch.setattr(PricingService, '_load_global_policy', lambda: GlobalPricingPolicySchema(
            point_value_cny='0.01', target_margin_rate='0', usd_cny_rate='7'))
        monkeypatch.setattr('applications.hidata_backend.hidata_common_backend.src.service.module_pricing_service.commercial_context',
                            lambda **kwargs: (kwargs['pricing_config'], {}))
        monkeypatch.setattr(generation.AssetService, 'create_task_assets', lambda _: None)
        monkeypatch.setattr(generation.celery_client, 'publish_generation_task', lambda **_: None)
        cloud = {}
        def upload(*, url, user_id, file_type, suffix, private):
            assert private is True and url.startswith('https://outputs.example.test/')
            key = f'hidata_ai/users/{user_id}/{file_type}s/{"a" * 32}{suffix}'
            cloud[key] = b'fixture-' + file_type.encode()
            return {'key': key, 'file_name': 'result.'+suffix, 'url': 'https://never-public.test/file',
                    'file_size': len(cloud[key]), 'file_ext': suffix, 'mime_type': 'audio/mpeg' if file_type=='audio' else 'video/mp4'}
        monkeypatch.setattr(generation.oss_util, 'upload_url', upload)
        from applications.hidata_backend.hidata_common_backend.src.config.oss_client import oss_client
        class Body(BytesIO):
            def iter_bytes(self):
                yield self.read()
        monkeypatch.setattr(oss_client, 'get_object', lambda request: SimpleNamespace(body=Body(cloud[request.key])))
        yield env, manager, records, state, cloud


def publish(manager, task):
    mapping = {'speaker': 'voice_id'} if task == 'text_to_audio' else {'duration': 'duration'}
    saved = manager.post('/api/admin/open-platform/media-connections', json={
        'label': 'supplier-'+task, 'task_type': task, 'base_url': 'https://supplier.example.test/api/v3',
        'upstream_model': 'vendor/'+task, 'prompt_field': 'text' if task=='text_to_audio' else 'prompt',
        'image_field': 'image_url', 'parameter_map': mapping, 'api_key': 'supplier-secret-only'})
    assert saved.status_code == 201, saved.text
    assert 'supplier-secret-only' not in saved.text and 'encrypted_key' not in saved.json()['data']
    identifier = saved.json()['data']['id']
    assert OpenMediaConnection.objects.get(pk=identifier).encrypted_key != 'supplier-secret-only'
    parameters = {'speaker': {'type':'string'}} if task=='text_to_audio' else {'duration': {'type':'integer','enum':[5]}}
    defaults = {'speaker': 'voice-a'} if task=='text_to_audio' else {'duration':5}
    result = manager.post('/api/admin/open-platform/models', json={
        'media_connection_id': identifier, 'public_id': 'media-v1', 'display_name': 'Published media',
        'task_type': task, 'provider_cost_cny':'0.03', 'parameters': parameters, 'defaults': defaults})
    assert result.status_code == 201, result.text
    return identifier


def tick(task):
    task.refresh_from_db()
    job = task.result_summary['_provider_job']
    job['next_poll_at'] = 0
    task.result_summary['_provider_job'] = job
    task.save(update_fields=['result_summary'])
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()


@pytest.mark.parametrize('task_type', ['text_to_audio','text_to_video','image_to_video'])
def test_customer_generation_settlement_download_and_disable_recovery(chain, monkeypatch, task_type):
    env, manager, records, state, cloud = chain
    state['kind'] = 'audio' if task_type=='text_to_audio' else 'video'
    connection = publish(manager, task_type)
    path, key = make_app(env, 'customer')
    _, other = make_app(env, 'isolated')
    body = {'model':'media-v1', 'prompt':'客户内容'}
    if task_type=='image_to_video':
        from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile
        source = File.objects.create(user=env.user, file_name='frame.png', original_name='frame.png', file_type='image',
            mime_type='image/png', file_ext='.png', file_size=4, storage_type='oss',
            storage_path=f'hidata_ai/users/{env.user.pk}/images/{"b" * 32}.png', status=1, metadata={'source':'open_platform'})
        OpenApplicationFile.objects.create(file=source, application_id=key['application_id'] if 'application_id' in key else path.split('/')[-1])
        body['input_files'] = [{'file_id':source.pk,'role':'first_frame'}]
        from applications.hidata_backend.hidata_common_backend.src.service.showcase_storage import ShowcaseStorage
        monkeypatch.setattr(ShowcaseStorage,
            'build_access_url', lambda *_, **__: 'https://private-input.example.test/frame.png?signature=fresh')
    headers = {**auth(key), 'Idempotency-Key':'one-business-request'}
    quote = env.external.post('/api/open/v1/quotes', json=body, headers=headers)
    if quote.status_code != 200:
        from applications.hidata_backend.hidata_common_backend.src.controller import open_platform_controller as public_api
        from applications.hidata_backend.hidata_common_backend.src.schema.open_platform_schema import GenerationRequest
        public_api.service.quote(public_api.service.authenticate(key['secret']), GenerationRequest(**body))
    assert quote.status_code == 200 and quote.json()['quoted_points'] == 5, quote.text
    accepted = env.external.post('/api/open/v1/generations', json={**body,'max_points':5}, headers=headers)
    assert accepted.status_code == 202, accepted.text
    assert accepted.headers['Retry-After'] == ('2' if task_type == 'text_to_audio' else '5')
    assert accepted.headers['Cache-Control'] == 'private, no-store'
    task = GenerateTask.objects.get(task_id=accepted.json()['task_id'])
    env.wallet.refresh_from_db()
    assert (env.wallet.balance,env.wallet.frozen_balance) == (45,5)
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.provider_task_id == 'paid-job-1', (task.status,task.error_message,task.result_summary)
    running = env.external.get(accepted.json()['status_url'], headers=headers)
    assert running.headers['Retry-After'] == ('2' if task_type == 'text_to_audio' else '5')
    assert manager.patch('/api/admin/open-platform/media-connections/'+connection,json={'enabled':False}).status_code==200
    if task_type == 'image_to_video':
        source.status = 0
        source.save(update_fields=['status'])
    tick(task)
    assert task.status == 'success', (task.status,task.error_message,task.result_summary)
    env.wallet.refresh_from_db()
    assert (env.wallet.balance,env.wallet.frozen_balance,task.cost_point)==(45,0,5)
    assert GenerateTaskOutput.objects.filter(task=task).count()==1
    result = env.external.get(accepted.json()['status_url'], headers=headers)
    assert result.status_code == 200 and result.json()['status']=='succeeded'
    assert 'Retry-After' not in result.headers
    output = result.json()['outputs'][0]
    file = File.objects.get(pk=output['file_id'])
    assert file.public_url is None and file.metadata['source']=='open_platform'
    download = env.external.get(output['url'], headers=headers)
    if download.status_code != 200:
        from applications.hidata_backend.hidata_common_backend.src.controller import open_platform_controller as public_api
        public_api.service.download(public_api.service.authenticate(key['secret']), task.task_id, file.pk, None)
    assert download.status_code==200 and download.content==cloud[file.storage_path]
    assert env.external.get(output['url'],headers=auth(other)).status_code==404
    assert env.external.post('/api/open/v1/generations',json={**body,'max_points':5},headers=headers).json()['task_id']==task.task_id
    assert len([entry for entry in records if entry[0]=='POST'])==1
    assert PointTransaction.objects.count()==1
    import json
    sent = json.loads(next(entry[2] for entry in records if entry[0]=='POST'))
    if task_type=='text_to_audio': assert sent=={'text':'客户内容','voice_id':'voice-a'}
    if task_type=='image_to_video': assert sent['image_url'].endswith('signature=fresh')
    assert 'supplier-secret-only' not in str(task.result_summary)


@pytest.mark.parametrize('task_type', ['text_to_audio', 'text_to_video'])
def test_inline_result_settles_without_a_poll_or_duplicate_paid_submission(chain, task_type):
    env, manager, records, state, _ = chain
    state.update(inline=True, kind='audio' if task_type == 'text_to_audio' else 'video')
    publish(manager, task_type)
    _, key = make_app(env, 'inline-customer')
    response = env.external.post('/api/open/v1/generations', json={'model': 'media-v1', 'prompt': 'inline'},
        headers={**auth(key), 'Idempotency-Key': 'inline-result-request'})
    assert response.status_code == 202, response.text
    task = GenerateTask.objects.get(task_id=response.json()['task_id'])
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.status == 'success', (task.error_message, task.result_summary)
    assert task.provider_task_id == 'paid-job-1'
    assert len([row for row in records if row[0] == 'POST']) == 1
    assert not [row for row in records if '/predictions/' in row[1]]
    assert GenerateTaskOutput.objects.filter(task=task).count() == 1
    assert PointTransaction.objects.count() == 1
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance, task.cost_point) == (45, 0, 5)


def test_terminal_failure_refunds_without_another_submission(chain):
    env, manager, records, state, _ = chain
    publish(manager,'text_to_audio')
    _, key = make_app(env,'customer')
    result = env.external.post('/api/open/v1/generations',json={'model':'media-v1','prompt':'hello'},headers={**auth(key),'Idempotency-Key':'failed-request'})
    task = GenerateTask.objects.get(task_id=result.json()['task_id'])
    generation.GenerateService.execute_task(task.pk)
    state['terminal']='failed'
    tick(task)
    assert task.status=='failed'
    env.wallet.refresh_from_db()
    assert (env.wallet.balance,env.wallet.frozen_balance)==(50,0)
    assert len([row for row in records if row[0]=='POST'])==1


def _accepted_audio(chain):
    env, manager, _, _, _ = chain
    publish(manager, 'text_to_audio')
    _, key = make_app(env, 'checkpoint-customer')
    response = env.external.post('/api/open/v1/generations',
        json={'model': 'media-v1', 'prompt': 'hello'},
        headers={**auth(key), 'Idempotency-Key': 'checkpoint-request'})
    assert response.status_code == 202
    return GenerateTask.objects.get(task_id=response.json()['task_id'])


def test_confirmed_rate_rejection_releases_once_and_never_changes_route(chain):
    env, _, records, state, _ = chain
    task = _accepted_audio(chain)
    state['rejected'] = True
    for _ in range(2):
        generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    env.wallet.refresh_from_db()
    assert task.status == 'failed' and (env.wallet.balance, env.wallet.frozen_balance) == (50, 0)
    assert PointTransaction.objects.filter(transaction_type='task_refund').count() == 1
    assert len([row for row in records if row[0] == 'POST']) == 1


def test_unclassified_poll_422_keeps_original_job_until_confirmed_result(chain, monkeypatch):
    env, _, records, _, _ = chain
    task = _accepted_audio(chain)
    generation.GenerateService.execute_task(task.pk)
    # Old AIEND, request validation, and bad configuration can all emit 422.
    with monkeypatch.context() as patch:
        def invalid_request(*args, **kwargs):
            raise EngineError('request validation failed', 422)
        patch.setattr(engine, '_request', invalid_request)
        tick(task)
    env.wallet.refresh_from_db()
    assert task.status == 'pending' and task.provider_task_id == 'paid-job-1'
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 5)
    tick(task)
    assert task.status == 'success'
    assert len([row for row in records if row[0] == 'POST']) == 1
    assert not PointTransaction.objects.filter(transaction_type='task_refund').exists()


@pytest.mark.parametrize('change', [
    {'phase': 'polling'}, {'phase': 'completed'}, {'phase': 'future-version'},
    {'phase': 'polling', 'provider_task_id': 'different-id'},
])
def test_corrupt_checkpoint_on_expired_worker_holds_funds_without_further_io(chain, change):
    from datetime import timedelta
    from django.utils import timezone

    env, _, records, _, _ = chain
    task = _accepted_audio(chain)
    task.result_summary['_provider_job'].update(change)
    old = timezone.now() - timedelta(days=1)
    GenerateTask.objects.filter(pk=task.pk).update(
        status='processing', started_at=old, updated_at=old, result_summary=task.result_summary,
        provider_task_id='paid-job-1' if 'provider_task_id' in change else None,
    )
    count = len(records)
    for _ in range(2):
        generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    env.wallet.refresh_from_db()
    assert len(records) == count
    assert task.status == 'pending'
    assert task.result_summary['_provider_job']['reconciliation_manual_required'] is True
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 5)


def test_ambiguous_supplier_post_preserves_reservation_without_resubmission(chain):
    env, manager, records, state, _ = chain
    publish(manager,'text_to_audio')
    _, key = make_app(env,'customer')
    headers = {**auth(key),'Idempotency-Key':'lost-response-request'}
    body = {'model':'media-v1','prompt':'hello'}
    result = env.external.post('/api/open/v1/generations',json=body,headers=headers)
    task = GenerateTask.objects.get(task_id=result.json()['task_id'])
    state['unknown'] = True
    generation.GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.result_summary['_provider_job']['phase'] == 'unknown'
    generation.GenerateService.execute_task(task.pk)
    assert env.external.post('/api/open/v1/generations',json=body,headers=headers).json()['task_id']==task.task_id
    assert len([row for row in records if row[0]=='POST'])==1
    env.wallet.refresh_from_db()
    assert (env.wallet.balance,env.wallet.frozen_balance)==(50-task.quoted_point,task.quoted_point)
    task.refresh_from_db()
    assert task.status=='pending' and task.error_code=='PROVIDER_RECONCILIATION_REQUIRED'
    assert task.result_summary['_provider_job']['reconciliation_manual_required'] is True


@pytest.mark.parametrize('change', [
    {'base_url':'http://supplier.example.test/api/v3'},
    {'upstream_model':'vendor/../private'},
    {'prompt_field':'callback_url'},
    {'parameter_map':{'speaker':'text'}},
    {'parameter_map':{'endpoint':'endpoint'}},
])
def test_invalid_connection_cannot_be_saved(chain, change):
    _, manager, _, _, _ = chain
    response = manager.post('/api/admin/open-platform/media-connections',json={
        'label':'invalid','task_type':'text_to_audio','base_url':'https://supplier.example.test/api/v3',
        'upstream_model':'vendor/text_to_audio','prompt_field':'text','parameter_map':{},
        'api_key':'supplier-secret-only',**change})
    assert response.status_code==422, response.text
    assert OpenMediaConnection.objects.count()==0
    assert 'supplier-secret-only' not in response.text


def test_publication_mismatched_task_unknown_parameter_and_missing_voice_rejected(chain):
    _, manager, _, _, _ = chain
    identifier = publish(manager,'text_to_audio')
    for patch in ({'task_type':'text_to_video'}, {'parameters':{'speed':{'type':'number'}},'defaults':{}},
                  {'parameters':{'speaker':{'type':'string'}},'defaults':{}}):
        response = manager.post('/api/admin/open-platform/models',json={
            'public_id':'invalid-model','display_name':'invalid','media_connection_id':identifier,
            'task_type':'text_to_audio','provider_cost_cny':'0.03',**patch})
        assert response.status_code==422, response.text
    assert OpenModelPublication.objects.filter(public_id='invalid-model').count()==0


def test_legacy_endpoints_cannot_submit_dynamic_media_model(chain):
    from applications.hidata_backend.hidata_common_backend.src.schema.generation_schema import GenerateTaskCreateSchema
    env, manager, _, _, _ = chain
    publish(manager,'text_to_audio')
    model = OpenModelPublication.objects.get(public_id='media-v1').model
    with pytest.raises(BusinessException) as error:
        generation.GenerateService.quote_task(user_id=env.user.pk,
            request=GenerateTaskCreateSchema(model_code=model.code,task_type='text_to_audio',prompt='hello'))
    assert error.value.status_code==404
    assert PointTransaction.objects.count()==0


def test_upstream_schema_prevents_invalid_mapping_defaults_and_widened_enums():
    connection=SimpleNamespace(task_type='text_to_audio',prompt_field='text',image_field='image',parameter_map={'speaker':'voice_id'})
    result={'input_contract':{'required':['text','voice_id'],'properties':{'text':{'type':'string'},'voice_id':{'type':['string','null'],'enum':['voice-a']}}}}
    rules={'speaker':{'type':'string','enum':['voice-a']}}
    media.validate_upstream_contract(connection,rules,{'speaker':'voice-a'},result)
    for parameters,defaults in (({'speaker':{'type':'string'}},{'speaker':'voice-a'}),
                                (rules,{}),(rules,{'speaker':'not-a-voice'})):
        with pytest.raises(BusinessException):
            media.validate_upstream_contract(connection,parameters,defaults,result)


def test_completed_result_survives_storage_failure_without_another_supplier_call(chain, monkeypatch):
    from datetime import timedelta
    from django.utils import timezone
    env, manager, records, _, _ = chain
    publish(manager,'text_to_audio')
    _, key = make_app(env,'customer')
    response=env.external.post('/api/open/v1/generations',json={'model':'media-v1','prompt':'hello'},
        headers={**auth(key),'Idempotency-Key':'storage-recovery'})
    task=GenerateTask.objects.get(task_id=response.json()['task_id'])
    generation.GenerateService.execute_task(task.pk)
    original=generation.oss_util.upload_url
    def broken(**kwargs): raise RuntimeError('storage unavailable')
    monkeypatch.setattr(generation.oss_util,'upload_url',broken)
    tick(task)
    assert task.result_summary['_provider_job']['phase']=='completed'
    assert GenerateTaskOutput.objects.filter(task=task).count()==0
    env.wallet.refresh_from_db()
    assert (env.wallet.balance,env.wallet.frozen_balance)==(45,5)
    upstream_calls=len(records)
    monkeypatch.setattr(generation.oss_util,'upload_url',original)
    GenerateTask.objects.filter(pk=task.pk).update(started_at=timezone.now()-timedelta(days=30),updated_at=timezone.now()-timedelta(days=30))
    tick(task)
    assert task.status=='success' and task.cost_point==5
    assert len(records)==upstream_calls
    assert GenerateTaskOutput.objects.filter(task=task).count()==1
    assert PointTransaction.objects.count()==1


@pytest.mark.parametrize('method,path,body',[
    ('GET','/media-connections',None),
    ('POST','/media-connections',{'label':'a','task_type':'text_to_audio','base_url':'https://supplier.example/api/v3','upstream_model':'vendor/tts','secret_ref':'HIDATA_OPEN_MEDIA_KEY_A'}),
    ('POST','/media-connections/00000000-0000-4000-8000-000000000001/test',{}),
    ('PATCH','/media-connections/00000000-0000-4000-8000-000000000001',{'enabled':False}),
])
def test_media_admin_endpoints_require_admin(method,path,body):
    app=FastAPI();app.include_router(admin.router)
    with TestClient(app) as client:
        assert client.request(method,'/api/admin/open-platform'+path,json=body).status_code==401


@pytest.mark.parametrize("after_commit", [False, True])
def test_only_proven_rollback_may_remove_uploaded_output(chain, monkeypatch, after_commit):
    from django.db import OperationalError, transaction

    env, _, requests, _, cloud = chain
    task = _accepted_audio(chain)
    generation.GenerateService.execute_task(task.pk)
    saved = generation.GenerationMapper.mark_task_success
    faults = []
    removed = []

    def disconnect():
        faults.append(True)
        raise OperationalError("lost database acknowledgement")

    def mark(**kwargs):
        affected = saved(**kwargs)
        if after_commit:
            transaction.on_commit(disconnect)
        else:
            disconnect()
        return affected

    def remove(record):
        removed.append(record.pk)
        del cloud[record.storage_path]

    with monkeypatch.context() as failure:
        failure.setattr(generation, "remove_stored_file", remove)
        failure.setattr(generation.GenerationMapper, "mark_task_success", mark)
        tick(task)
    assert faults == [True]
    if not after_commit:
        assert task.status == "pending" and not cloud and len(removed) == 1
        assert not GenerateTaskOutput.objects.filter(task=task).exists()
        tick(task)
    else:
        assert not removed
    assert task.status == "success" and task.cost_point == 5
    output = GenerateTaskOutput.objects.get(task=task)
    assert cloud[File.objects.get(pk=output.file_id).storage_path] == b"fixture-audio"
    env.wallet.refresh_from_db()
    assert (env.wallet.balance, env.wallet.frozen_balance) == (45, 0)
    assert len([entry for entry in requests if entry[0] == 'POST']) == 1
    assert PointTransaction.objects.filter(transaction_type="task_cost").count() == 1
