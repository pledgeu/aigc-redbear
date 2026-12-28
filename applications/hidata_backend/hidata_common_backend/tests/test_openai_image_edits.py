"""Editing keeps uploaded inputs, idempotency, original tasks and paid settlement together."""
import base64
from io import BytesIO

from PIL import Image
import pytest

from applications.hidata_backend.hidata_common_backend.tests.test_open_chat import chat_env, request_body, sdk_http_client
from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import tick
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import auth
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiModel
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenModelPublication
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.service import open_runtime_service, open_local_storage
from applications.hidata_backend.hidata_common_backend.src.service.files_service import file_security_scanner
from applications.hidata_backend.hidata_common_backend.src.config.aiend_client import aiend_client

# Shared fixture dependencies remain explicit for pytest.
from applications.hidata_backend.hidata_common_backend.tests.test_open_chat import environment


@pytest.fixture
def edit_env(chat_env, monkeypatch, tmp_path):
    env, key, _, _ = chat_env
    from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
    from applications.hidata_backend.shared.providers.open_runtime_protocol import compile_card
    catalog = compile_card({'name': 'edit-fixture', 'type': 'image', 'param_schema': {
        'mode': {'type': 'enum', 'enum': ['text-to-image', 'image-edit'], 'default': 'text-to-image'},
        'images': {'type': 'upload', 'max_items': 4},
        'output_format': {'type': 'enum', 'enum': ['png', 'jpeg'], 'default': 'png'},
    }})
    catalog['key_fingerprint'] = 'fixture-key-hash'
    conn = OpenMediaConnection.objects.get(upstream_model='chat-fixture')
    conn.upstream_model, conn.task_type, conn.catalog = 'edit-fixture', 'text_to_image', catalog
    conn.parameter_map = catalog['parameter_map']
    conn.save()
    row = OpenModelPublication.objects.get(public_id='chat-fixture')
    row.public_id, row.task_type, row.input_schema, row.defaults = 'edit-fixture', 'text_to_image', catalog['input_schema'], catalog['defaults']
    row.save()
    model = AiModel.objects.get(pk=row.model_id)
    model.model_type, model.input_types, model.output_types = 'image', ['text', 'image'], ['image']
    model.save()
    open_runtime_service.runtime_connection.cache_clear()
    monkeypatch.setenv('HISPEED_LOCAL_STORAGE_DIR', str(tmp_path))
    monkeypatch.setattr(open_local_storage, 'enabled', lambda: True)
    monkeypatch.setattr(file_security_scanner, 'scan_stream', lambda stream: 'clean')
    monkeypatch.setattr(aiend_client, 'open_media_upload', lambda *args: {'url': 'https://inputs.example.test/source.png'})
    content = BytesIO()
    Image.new('RGB', (2, 2), 'blue').save(content, 'PNG')
    raw = content.getvalue()
    payloads = []
    def upstream(action, payload):
        if action == 'estimate':
            return {'effective_total_rmb': '0.03'}
        payloads.append(payload)
        return {'provider_task_id': 'paid-image-one', 'state': 'completed', 'result': {
            'images': [{'b64_json': base64.b64encode(raw).decode(), 'verified_image_format': 'png'}],
            'usage': {'provider_cost_cny': '0.006', 'generation_calls': 1}}}
    monkeypatch.setattr(aiend_client, 'open_media', upstream)
    monkeypatch.setenv('HISPEED_OPENAI_SYNC_WAIT_SECONDS', '0')
    return env, key, raw, payloads


def test_official_sdk_multipart_edit_and_replay_have_one_input_and_one_paid_task(edit_env):
    from openai import OpenAI, APIStatusError
    env, key, raw, payloads = edit_env
    client = OpenAI(api_key=key['secret'], base_url='http://testserver/api/open/v1', http_client=sdk_http_client(env.external), max_retries=0)
    options = dict(model='edit-fixture', image=('source.png', raw, 'image/png'), prompt='Make it red',
                   extra_headers={'Idempotency-Key': 'one-image-edit'})
    with pytest.raises(APIStatusError) as error:
        client.images.edit(**options)
    assert error.value.status_code == 504
    assert error.value.response.headers['x-should-retry'] == 'false'
    task = GenerateTask.objects.get()
    assert task.params['mode'] == 'image-edit'
    assert len(task.input_files) == 1
    assert File.objects.count() == 1
    tick(task)
    assert task.status == 'success', (task.error_code, task.error_message)
    assert payloads[0]['payload']['operation'] == 'edit'
    assert payloads[0]['payload']['attachments'] == ['https://inputs.example.test/source.png']
    assert payloads[0]['payload']['params']['images'] == ['https://inputs.example.test/source.png']
    result = client.images.edit(**options, response_format='url')
    assert len(result.data) == 1 and '/images/results/' in result.data[0].url
    assert File.objects.count() == 2
    assert GenerateTask.objects.count() == PointTransaction.objects.filter(transaction_type='task_cost').count() == 1


def test_json_base64_edit_streams_real_completed_event_with_measured_output_size(edit_env, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import openai_image_service
    env, key, raw, _ = edit_env
    monkeypatch.setenv('HISPEED_OPENAI_SYNC_WAIT_SECONDS', '5')
    original = openai_image_service.get
    def progress(caller, task_id):
        task = GenerateTask.objects.get(task_id=task_id)
        if task.status != 'success':
            tick(task)
        return original(caller, task_id)
    monkeypatch.setattr(openai_image_service, 'get', progress)
    response = env.external.post('/api/open/v1/images/edits', json={
        'model': 'edit-fixture', 'prompt': 'Red cup', 'stream': True, 'partial_images': 0,
        'images': [{'image_url': 'data:image/png;base64,' + base64.b64encode(raw).decode()}],
    }, headers={**auth(key), 'Idempotency-Key': 'stream-image-edit'})
    assert response.status_code == 200
    assert 'event: image_edit.completed' in response.text
    assert '"size":"2x2"' in response.text and '"usage":null' in response.text
    assert 'partial_image' not in response.text
    assert GenerateTask.objects.get().status == 'success'


def test_unsupported_mask_and_invalid_images_never_freeze_or_leave_uploads(edit_env):
    env, key, raw, _ = edit_env
    for files in (
        [('image', ('source.png', b'invalid', 'image/png'))],
        [('image', ('source.png', raw, 'image/png')), ('mask', ('mask.png', raw, 'image/png'))],
    ):
        response = env.external.post('/api/open/v1/images/edits',
            data={'model': 'edit-fixture', 'prompt': 'Red cup'}, files=files, headers=auth(key))
        assert response.status_code == 422, response.text
    assert not GenerateTask.objects.exists() and not PointTransaction.objects.exists() and not File.objects.exists()


def test_remote_https_image_with_default_port_uses_pinned_public_host(monkeypatch):
    import httpx
    from applications.hidata_backend.hidata_common_backend.src.service import openai_image_inputs as assets
    original=httpx.Client
    seen=[]
    def download(request):
        seen.append(request)
        assert request.url.host=='93.184.216.34'
        assert request.headers['Host']=='images.example.test'
        assert request.extensions['sni_hostname']=='images.example.test'
        assert 'Authorization' not in request.headers
        return httpx.Response(200,content=b'actual-image-bytes')
    monkeypatch.setattr(assets,'public_addresses',lambda host:['93.184.216.34'])
    monkeypatch.setattr(assets.httpx,'Client',lambda **kwargs:original(transport=httpx.MockTransport(download),**kwargs))
    assert assets.remote_image('https://images.example.test/source.png')==b'actual-image-bytes'
    assert len(seen)==1
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import OpenError
    for url in ['http://images.example.test/a','https://name:password@images.example.test/a','https://images.example.test:8443/a']:
        with pytest.raises(OpenError):assets.remote_image(url)
    assert len(seen)==1
