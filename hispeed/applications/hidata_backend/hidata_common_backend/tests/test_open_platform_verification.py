"""Acceptance tooling exercises budgets, replay keys and actual local media probing."""
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
from types import SimpleNamespace
import wave

import pytest

from applications.hidata_backend.hidata_common_backend.scripts import verify_open_platform as verify


@pytest.fixture
def media_files(tmp_path):
    image = tmp_path / 'fixture.gif'
    image.write_bytes(base64.b64decode('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'))
    audio = tmp_path / 'fixture.wav'
    with wave.open(str(audio), 'wb') as stream:
        stream.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
        stream.writeframes(b'\0' * 1600)
    return {'image': image, 'audio': audio}


@pytest.mark.parametrize('kind', ['image', 'audio', 'video'])
def test_verify_downloaded_media_and_preserve_configured_idempotency(tmp_path, media_files, kind):
    if kind in {'audio', 'video'} and not shutil.which('ffprobe'):
        pytest.skip('media probe unavailable')
    if kind == 'video':
        if not shutil.which('ffmpeg'):
            pytest.skip('fixture encoder unavailable')
        source = tmp_path / 'fixture.mp4'
        subprocess.run([shutil.which('ffmpeg'), '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=16x16:d=0.2',
                        '-an', '-c:v', 'mpeg4', str(source)], check=True, timeout=30)
    else:
        source = media_files[kind]
    case = {'name': kind, 'model': kind+'-v1', 'prompt': 'private prompt', 'max_points': 5,
            'idempotency_key': 'durable-'+kind}
    calls = []
    class Client:
        def quote(self, *args, **kwargs):
            return {'quoted_points': 3}
        def generate(self, *args, **kwargs):
            calls.append(kwargs)
            return {'task_id': 'task-1'}
        def wait(self, task, **kwargs):
            return {**task, 'status': 'succeeded', 'charged_points': 3, 'outputs': [{'type': kind, 'file_id': 7}]}
        def download_output(self, output, destination):
            destination.write_bytes(source.read_bytes())
    report = {}
    verify.run_case(Client(), case, {kind+'-v1': {'modality': kind}}, report, lambda: None, tmp_path, True, 30)
    assert report['status'] == 'verified'
    assert report['outputs'][0]['format_check'] == 'passed'
    assert calls[0]['idempotency_key'] == 'durable-'+kind
    assert calls[0]['max_points'] == 5
    assert 'private prompt' not in json.dumps(report)
    assert 'durable-'+kind not in json.dumps(report)


def test_quote_budget_rejects_before_submission(tmp_path):
    class Client:
        def quote(self, *args, **kwargs):
            return {'quoted_points': 100}
        def generate(self, *args, **kwargs):
            pytest.fail('must not submit over budget')
    case = {'name': 'image', 'model': 'image-v1', 'prompt': 'hello', 'max_points': 3}
    with pytest.raises(ValueError, match='budget'):
        verify.run_case(Client(), case, {'image-v1': {'modality': 'image'}}, {}, lambda: None, tmp_path, True, 30)


def test_manifest_requires_distinct_replay_keys_and_report_is_atomic(tmp_path):
    case = {'name': 'one', 'model': 'image-v1', 'prompt': 'hello', 'max_points': 3, 'idempotency_key': 'persisted-key'}
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'cases': [case]}))
    assert verify.load_cases(manifest) == [case]
    manifest.write_text(json.dumps({'cases': [case, {**case, 'name': 'two'}]}))
    with pytest.raises(ValueError, match='distinct'):
        verify.load_cases(manifest)
    report = tmp_path / 'results/report.json'
    verify.write_report(report, {'status': 'accepted', 'task_id': 'task-1'})
    assert json.loads(report.read_text())['task_id'] == 'task-1'
    assert list(report.parent.iterdir()) == [report]


@pytest.fixture
def offline_services(monkeypatch):
    """Allow the acceptance SDK to connect only to the fixture loopback server."""
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def loopback_connect(sock, address):
        assert address[0] in {"127.0.0.1", "::1"}
        return connect(sock, address)

    def loopback_connect_ex(sock, address):
        assert address[0] in {"127.0.0.1", "::1"}
        return connect_ex(sock, address)

    monkeypatch.setattr(socket.socket, 'connect', loopback_connect)
    monkeypatch.setattr(socket.socket, 'connect_ex', loopback_connect_ex)


@pytest.fixture
def cli_api(monkeypatch, tmp_path, media_files):
    state = SimpleNamespace(requests=[], jobs={}, quoted_points=3, charged_points=0)
    task_path = '/api/open/v1/generations/GT-cli-1'
    output_path = task_path + '/outputs/7'

    def task(status):
        return {'task_id': 'GT-cli-1', 'status': status, 'status_url': task_path,
                'charged_points': 3 if status == 'succeeded' else 0,
                'outputs': [{'type': 'image', 'file_id': 7, 'url': output_path}] if status == 'succeeded' else []}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, body):
            payload = json.dumps(body).encode() if isinstance(body, dict) else body
            self.send_response(status)
            self.send_header('Content-Type', 'application/json' if isinstance(body, dict) else 'image/gif')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            state.requests.append(('GET', self.path, self.headers.get('Authorization'), None))
            if self.path == '/api/open/v1/models':
                self.reply(200, {'items': [{'id': 'image-v1', 'modality': 'image'}]})
            elif self.path == task_path:
                self.reply(200, task('succeeded'))
            elif self.path == output_path:
                self.reply(200, media_files['image'].read_bytes())
            else:
                self.reply(404, {'error': {'code': 'not_found'}})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            state.requests.append(('POST', self.path, self.headers.get('Authorization'), body))
            if self.path == '/api/open/v1/quotes':
                self.reply(200, {'quoted_points': state.quoted_points})
                return
            if self.path != '/api/open/v1/generations':
                self.reply(404, {'error': {'code': 'not_found'}})
                return
            key = self.headers.get('Idempotency-Key')
            assert key
            if key in state.jobs and state.jobs[key] != body:
                self.reply(409, {'error': {'code': 'idempotency_conflict'}})
                return
            if key not in state.jobs:
                state.jobs[key] = body
                state.charged_points += 3
            self.reply(202, task('queued'))

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=lambda: server.serve_forever(poll_interval=.02), daemon=True)
    worker.start()
    monkeypatch.setenv('HIDATA_BASE_URL', f'http://127.0.0.1:{server.server_port}/api/open/v1')
    monkeypatch.setenv('HIDATA_API_KEY', 'fixture-cli-private-key')
    # The image scenario probes with Pillow and never invokes this binary.
    monkeypatch.setattr(verify.shutil, 'which', lambda command: '/fixture/ffprobe')
    case = {'name': 'image', 'model': 'image-v1', 'prompt': 'fixture private prompt',
            'max_points': 5, 'idempotency_key': 'fixture-durable-cli-key'}
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({'cases': [case]}))
    report = tmp_path / 'results/report.json'
    try:
        yield state, case, manifest, report
    finally:
        server.shutdown()
        worker.join(timeout=3)
        server.server_close()


def test_cli_main_quote_uses_real_sdk_without_submitting(monkeypatch, cli_api, capsys):
    state, _, manifest, report = cli_api
    monkeypatch.setattr(sys, 'argv', ['verify_open_platform', str(manifest), '--report', str(report)])
    assert verify.main() == 0
    result = json.loads(report.read_text())
    assert result['mode'] == 'quote'
    assert result['cases'][0]['status'] == 'quoted'
    assert result['cases'][0]['quoted_points'] == 3
    assert not state.jobs
    assert state.charged_points == 0
    assert [request[1] for request in state.requests] == ['/api/open/v1/models', '/api/open/v1/quotes']
    visible = report.read_text() + capsys.readouterr().out
    assert 'fixture-cli-private-key' not in visible
    assert 'fixture private prompt' not in visible


def test_cli_execute_replays_same_task_and_verifies_downloaded_image(monkeypatch, cli_api, capsys):
    state, case, manifest, report = cli_api
    monkeypatch.setattr(sys, 'argv', ['verify_open_platform', str(manifest), '--report', str(report), '--execute', '--timeout', '10'])
    for _ in range(2):
        assert verify.main() == 0
        result = json.loads(report.read_text())
        assert result['status'] == 'passed'
        assert result['verified_modalities'] == ['image']
        assert result['three_media_verified'] is False
        assert result['cases'][0]['task_id'] == 'GT-cli-1'
        assert result['cases'][0]['outputs'][0]['format_check'] == 'passed'
        assert result['cases'][0]['charged_points'] == 3
    assert list(state.jobs) == [case['idempotency_key']]
    assert state.charged_points == 3
    assert state.jobs[case['idempotency_key']]['max_points'] == 5
    assert all(request[2] == 'Bearer fixture-cli-private-key' for request in state.requests)
    assert any(request[1].endswith('/outputs/7') for request in state.requests)
    visible = report.read_text() + capsys.readouterr().out
    for private in ('fixture-cli-private-key', case['prompt'], case['idempotency_key']):
        assert private not in visible
    manifest.write_text(json.dumps({'cases': [{**case, 'prompt': 'changed private prompt'}]}))
    assert verify.main() == 1
    rejected = json.loads(report.read_text())
    assert rejected['cases'][0]['error_type'] == 'ApiError'
    assert len(state.jobs) == 1
    assert state.charged_points == 3
    assert 'changed private prompt' not in report.read_text() + capsys.readouterr().out


def test_cli_execute_stops_before_generation_when_quote_exceeds_budget(monkeypatch, cli_api):
    state, _, manifest, report = cli_api
    state.quoted_points = 100
    monkeypatch.setattr(sys, 'argv', ['verify_open_platform', str(manifest), '--report', str(report), '--execute'])
    assert verify.main() == 1
    result = json.loads(report.read_text())
    assert result['cases'][0]['status'] == 'failed'
    assert result['cases'][0]['error_type'] == 'ValueError'
    assert not state.jobs
    assert state.charged_points == 0
