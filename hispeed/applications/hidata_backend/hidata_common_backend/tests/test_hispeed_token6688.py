"""Administrator-configured supplier credentials reach the customer Key execution path."""
import json

import httpx
from httpx._client import Client as HttpClient

from applications.hidata_backend.hidata_common_backend.tests.test_open_media_connections import chain, tick
from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import environment, make_app, auth
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_media_connection_model import OpenMediaConnection
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_aiend.src.controller import open_media_controller as engine


def test_hispeed_admin_music_connection_to_customer_key_execution(chain, monkeypatch):
    env, manager, _, _, _ = chain
    seen = []
    def supplier(request):
        assert request.headers['Authorization'] == 'Bearer supplier-secret-only'
        assert request.headers['Host'] == 'supplier.example.test'
        seen.append((request.method, request.url.path, request.content))
        if request.url.path == '/v1/skills/models/music':
            return httpx.Response(200, json={'name': 'music', 'type': 'audio', 'params': [
                {'name': 'mode', 'enum': ['song', 'instrumental']},
                {'name': 'duration', 'min': 10, 'max': 360}]})
        if request.url.path == '/api/v1/model-runtime/invoke':
            body = json.loads(request.content)
            assert body['lane_id'] == 'music@APM:default'
            assert body['params'] == {'prompt': 'original music', 'mode': 'instrumental', 'duration': 10,
                                      'operation': 'generate', 'version': 'chirp-v6'}
            assert body['client_request_id'] == GenerateTask.objects.get().task_id
            return httpx.Response(200, json={'task_id': 'music-paid-1', 'status': 'pending'})
        assert request.url.path == '/v1/tasks/music-paid-1'
        return httpx.Response(200, json={'id': 'music-paid-1', 'status': 'completed', 'is_final': True,
            'channel_id': 'music@APM:default', 'billing': {'actual_cost_credits': '0.03'},
            'result': {'audios': [{'url': 'https://outputs.example.test/track.mp3'}]}})
    monkeypatch.setattr(engine.httpx, 'Client', lambda **kwargs: HttpClient(transport=httpx.MockTransport(supplier), **kwargs))
    saved = manager.post('/api/admin/open-platform/media-connections', json={
        'label': 'testMusic', 'protocol': 'token6688_v1', 'task_type': 'text_to_audio',
        'base_url': 'https://supplier.example.test', 'upstream_model': 'sn-music',
        'lane_id': 'music@APM:default', 'parameter_map': {'music_mode': 'mode', 'duration': 'duration'},
        'api_key': 'supplier-secret-only'})
    assert saved.status_code == 201, saved.text
    connection = OpenMediaConnection.objects.get(pk=saved.json()['data']['id'])
    assert connection.lane_id == 'music@APM:default'
    assert 'supplier-secret-only' not in saved.text
    published = manager.post('/api/admin/open-platform/models', json={
        'media_connection_id': str(connection.pk), 'public_id': 'hispeed-music-v1', 'display_name': 'HiSpeed Music',
        'task_type': 'text_to_audio', 'provider_cost_cny': '0.03',
        'parameters': {'music_mode': {'type': 'string', 'enum': ['instrumental']},
                       'duration': {'type': 'integer', 'enum': [10]}},
        'defaults': {'music_mode': 'instrumental', 'duration': 10}})
    assert published.status_code == 201, published.text
    _, key = make_app(env, 'customer')
    _, other_key = make_app(env, 'isolated')
    body = {'model': 'hispeed-music-v1', 'prompt': 'original music', 'max_points': 5}
    headers = {**auth(key), 'Idempotency-Key': 'hispeed-music-business-one'}
    accepted = env.external.post('/api/open/v1/generations', json=body, headers=headers)
    assert accepted.status_code == 202, accepted.text
    task = GenerateTask.objects.get(task_id=accepted.json()['task_id'])
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService
    GenerateService.execute_task(task.pk)
    task.refresh_from_db()
    assert task.provider_task_id == 'music-paid-1'
    # Disable new admissions while the immutable accepted route completes normally.
    assert manager.patch('/api/admin/open-platform/media-connections/'+str(connection.pk), json={'enabled': False}).status_code == 200
    tick(task)
    assert task.status == 'success', (task.error_message, task.result_summary)
    result = env.external.get(accepted.json()['status_url'], headers=headers)
    assert result.status_code == 200 and result.json()['charged_points'] == 5
    download = env.external.get(result.json()['outputs'][0]['url'], headers=headers)
    assert download.status_code == 200 and download.content == b'fixture-audio'
    assert env.external.get(result.json()['outputs'][0]['url'], headers=auth(other_key)).status_code == 404
    replay = env.external.post('/api/open/v1/generations', json=body, headers=headers)
    assert replay.json()['task_id'] == task.task_id
    assert len([request for request in seen if request[0] == 'POST']) == 1
    assert GenerateTaskOutput.objects.filter(task=task).count() == PointTransaction.objects.count() == 1
    assert 'supplier-secret-only' not in result.text + str(task.result_summary)
