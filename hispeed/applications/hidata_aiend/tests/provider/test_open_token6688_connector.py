"""Administrator-configured music protocol, isolated from the supplier network."""
import json

import httpx
import pytest

from applications.hidata_aiend.src.controller import open_media_controller as connector
from applications.hidata_aiend.src.utils.exception import BusinessException
from applications.hidata_backend.shared.providers.open_media_protocol import MediaConnectionSnapshot


@pytest.fixture
def music(monkeypatch):
    monkeypatch.setenv('HIDATA_OPEN_MEDIA_KEY_MUSIC', 'private-test-supplier-key')
    pool = connector.MediaClientPool()
    monkeypatch.setattr(connector, '_clients', pool)
    yield {'protocol': 'token6688_v1', 'task_type': 'text_to_audio', 'base_url': 'https://music.example.test',
           'upstream_model': 'sn-music', 'prompt_field': 'prompt', 'lane_id': 'music@APM:default',
           'parameter_map': {'music_mode': 'mode', 'music_title': 'title', 'music_style': 'style',
                             'lyrics': 'lyrics', 'vocal_gender': 'vocal_gender', 'duration': 'duration'},
           'secret_ref': 'HIDATA_OPEN_MEDIA_KEY_MUSIC'}
    pool.close()


def test_music_protocol_restricts_operation_capability_and_maps(music):
    assert MediaConnectionSnapshot(**music).lane_id == 'music@APM:default'
    for change in ({'task_type': 'image_to_video'}, {'upstream_model': 'whisper-1'},
                   {'prompt_field': 'text'}, {'parameter_map': {'speaker': 'mode'}},
                   {'lane_id': '../private'}, {'parameter_map': {'music_mode': 'operation'}}):
        with pytest.raises(ValueError):
            MediaConnectionSnapshot(**{**music, **change})
    with pytest.raises(ValueError):
        MediaConnectionSnapshot(**{**music, 'protocol': 'wavespeed_v3'})


def test_music_probe_returns_matching_scalar_contract(music, monkeypatch):
    calls = []
    def call(conn, method, path):
        calls.append((method, path))
        return {'name': 'music', 'type': 'audio', 'params': [
            {'name': 'mode', 'type': 'select', 'enum': ['song', 'instrumental']},
            {'name': 'duration', 'type': 'number', 'min': 10, 'max': 360},
            {'name': 'audio_url', 'type': 'string'}]}
    monkeypatch.setattr(connector, '_request', call)
    result = connector.probe(connector.ProbeRequest(connection=music)).data
    assert calls == [('GET', '/v1/skills/models/music')]
    assert result['input_contract']['required'] == ['prompt']
    assert result['input_contract']['properties']['duration'] == {'type': 'integer', 'minimum': 10, 'maximum': 360}
    assert 'audio_url' not in result['input_contract']['properties']


def test_music_submit_uses_saved_connection_and_nested_params(music, monkeypatch):
    calls = []
    def call(conn, method, path, body):
        calls.append((conn.base_url, method, path, body))
        return {'task_id': 'paid-123', 'result': None, 'status': 'pending'}
    monkeypatch.setattr(connector, '_request', call)
    result = connector.job(connector.JobRequest(connection=music, action='submit', client_request_id='hispeed-task-1',
        payload={'prompt': 'calm piano', 'mode': 'instrumental', 'title': 'Test', 'duration': 10})).data
    assert result['provider_task_id'] == 'paid-123' and result['state'] == 'submitted'
    _, method, path, body = calls[0]
    assert (method, path) == ('POST', '/api/v1/model-runtime/invoke')
    assert body == {'model_id': 'sn-music', 'modality': 'audio', 'operation': 'generate',
        'params': {'prompt': 'calm piano', 'operation': 'generate', 'mode': 'instrumental',
                   'version': 'chirp-v6', 'title': 'Test', 'duration': 10},
        'lane_id': 'music@APM:default', 'client_request_id': 'hispeed-task-1'}


@pytest.mark.parametrize('payload', [
    {'prompt': ''}, {'prompt': 'hello', 'mode': 'other'},
    {'prompt': 'hello', 'mode': 'instrumental', 'lyrics': 'not allowed'},
    {'prompt': 'hello', 'duration': True}, {'prompt': 'hello', 'duration': 1},
    {'prompt': 'hello', 'operation': 'extend'},
])
def test_music_invalid_input_is_rejected_before_paid_transport(music, monkeypatch, payload):
    monkeypatch.setattr(connector, '_request', lambda *args: pytest.fail('paid transport must not run'))
    with pytest.raises(BusinessException) as error:
        connector.job(connector.JobRequest(connection=music, action='submit', payload=payload))
    assert error.value.submission_rejected


def test_music_query_uses_final_flag_and_returns_every_track(music, monkeypatch):
    response = {'id': 'paid-123', 'status': 'needs_review', 'is_final': False}
    monkeypatch.setattr(connector, '_request', lambda conn, method, path: response)
    request = connector.JobRequest(connection=music, action='poll', provider_task_id='paid-123')
    assert connector.job(request).data['state'] == 'processing'
    response.update(status='completed', is_final=True, channel_id='music@APM:default',
        result={'audios': [{'url': 'https://outputs.example/a.mp3', 'title': 'Track A'},
                           {'url': 'https://outputs.example/b.mp3', 'title': 'Track B'}]},
        billing={'actual_cost_credits': '0.49'})
    result = connector.job(request).data['result']
    assert len(result['audios']) == 2
    assert result['usage'] == {'provider_cost_cny': '0.49', 'output_count': 2, 'generation_calls': 1}
    response['cdn_pending'] = True
    with pytest.raises(BusinessException) as error:
        connector.job(request)
    assert error.value.status_code == 502
    response.update(cdn_pending=False, channel_id='music@different:lane')
    with pytest.raises(BusinessException):
        connector.job(request)


@pytest.mark.parametrize('change', [{'id': 'wrong'}, {'status': 'failed'}, {'error': 'rejected'},
                                  {'result': {'audios': [{'url': 'http://127.0.0.1/private'}]}}])
def test_music_query_identity_terminal_and_media_validation(music, monkeypatch, change):
    response = {'id': 'paid-123', 'status': 'completed', 'is_final': True, 'channel_id': 'music@APM:default',
                'result': {'audios': [{'url': 'https://outputs.example/a.mp3'}]}, **change}
    monkeypatch.setattr(connector, '_request', lambda *args: response)
    with pytest.raises(BusinessException):
        connector.job(connector.JobRequest(connection=music, action='poll', provider_task_id='paid-123'))


@pytest.mark.parametrize('status', [200, 500])
def test_music_accepted_id_survives_error_envelope_and_uses_pinned_transport(music, monkeypatch, status):
    real_client = httpx.Client
    seen = []
    def receive(request):
        seen.append(request)
        assert request.url.host == '93.184.216.34'
        assert request.headers['host'] == 'music.example.test'
        assert request.extensions['sni_hostname'] == 'music.example.test'
        assert request.headers['authorization'] == 'Bearer private-test-supplier-key'
        return httpx.Response(status, json={'task_id': 'accepted-123', 'error': {'code': 'transient'}})
    monkeypatch.setattr(connector, '_address', lambda host: '93.184.216.34')
    monkeypatch.setattr(connector.httpx, 'Client', lambda **kwargs: real_client(transport=httpx.MockTransport(receive), **kwargs))
    task = connector._request(MediaConnectionSnapshot(**music), 'POST', '/api/v1/model-runtime/invoke', {'params': {}})
    assert task['task_id'] == 'accepted-123' and len(seen) == 1
    assert json.loads(seen[0].content) == {'params': {}}
