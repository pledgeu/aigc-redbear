"""Launcher safety checks use temporary files and an isolated local HTTP process."""
import importlib.util
import json
import os
from pathlib import Path
import stat
from unittest.mock import patch

import pytest

SPEC = importlib.util.spec_from_file_location('hidata_local_dev', Path(__file__).parents[1] / 'scripts/local_dev.py')
dev = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dev)


def configuration(root):
    environment = {'APP_ENV': 'development', 'HIDATA_AIEND_SERVICE_URL': 'http://127.0.0.1:8300',
                   'GENERATION_OUTBOX_SCOPE': 'launcher-qa', 'GENERATION_STREAM_KEY': 'generation:tasks:launcher-qa'}
    return {'root': str(root), 'environments': {'aiend': environment, 'backend': environment}}


def test_foreign_worktree_port_is_rejected_without_signaling_any_process(tmp_path):
    service = ('backend', 8301, '/health', '.', 'backend.main:app')
    with patch.object(dev, 'ROOT', tmp_path), patch.object(dev, 'run_output', return_value='123'), \
            patch.object(dev, 'owns_service', return_value=False), patch.object(os, 'kill') as kill:
        with pytest.raises(RuntimeError, match='其他工作区'):
            dev.service_pid(service)
        kill.assert_not_called()


def test_identity_requires_actual_module_and_matching_working_directory(tmp_path):
    service = ('backend', 8301, '/health', '.', 'backend.main:app')
    with patch.object(dev, 'ROOT', tmp_path), patch.object(dev, 'process_cwd', return_value=tmp_path):
        for command, expected in [
            ('python -m uvicorn backend.main:app --port 8301', True),
            ('python -m uvicorn other.main:app --port 8301', False),
            ('zsh -lc "echo python -m uvicorn backend.main:app"', False),
        ]:
            with patch.object(dev, 'process_command', return_value=command):
                assert dev.owns_service(service, 123) is expected
    with patch.object(dev, 'ROOT', tmp_path), patch.object(dev, 'process_cwd', return_value=tmp_path / 'other'):
        assert not dev.owns_service(service, 123)


def test_configuration_excludes_unrelated_credentials_but_keeps_aliases():
    environment = {'DATABASE_NAME': 'qa', 'DEV_DATABASE_NAME': 'qa', 'CODEX_SESSION_TOKEN': 'exclude',
                   'OPENAI_API_KEY': 'provider', 'PATH': '/bin'}
    assert dev.filtered_environment(environment, {'DATABASE_NAME', 'OPENAI_API_KEY'}) == {
        'DATABASE_NAME': 'qa', 'DEV_DATABASE_NAME': 'qa', 'OPENAI_API_KEY': 'provider'}


def test_local_configuration_is_private_and_can_bootstrap_after_services_stop(tmp_path):
    path = tmp_path / 'runtime' / 'environment.json'
    dev.write_private_json(path, configuration(tmp_path))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    with patch.object(dev, 'ROOT', tmp_path), patch.object(dev, 'CONFIG', path), \
            patch.object(dev, 'service_pid', return_value=None), patch.object(dev, 'application_keys', return_value=set()):
        assert dev.load_configuration() == configuration(tmp_path)
    assert list(path.parent.iterdir()) == [path]


def test_configuration_rejects_other_worktree_and_wrong_aiend_target(tmp_path):
    path = tmp_path / 'environment.json'
    dev.write_private_json(path, configuration(tmp_path / 'other'))
    with patch.object(dev, 'ROOT', tmp_path), patch.object(dev, 'CONFIG', path), \
            patch.object(dev, 'service_pid', return_value=None), patch.object(dev, 'application_keys', return_value=set()):
        with pytest.raises(RuntimeError, match='其他工作区'):
            dev.load_configuration()
        data = configuration(tmp_path)
        data['environments']['backend']['HIDATA_AIEND_SERVICE_URL'] = 'http://127.0.0.1:9999'
        dev.write_private_json(path, data)
        with pytest.raises(RuntimeError, match='AIEND 地址'):
            dev.load_configuration()


@pytest.mark.parametrize('app,api_port', [
    ('frontend', 8301), ('manage-frontend', 8301),
    ('canvas-frontend', 8303),
])
def test_frontend_routing_uses_this_suite_and_excludes_provider_credentials(tmp_path, app, api_port):
    data = configuration(tmp_path)
    data['environments']['backend']['PROVIDER_SECRET'] = 'not-for-vite'
    service = next(entry for entry in dev.SERVICES if entry[0] == app)
    env = dev.service_environment(service, data, '/node24/bin/node')
    assert env['VITE_API_BASE_URL'] == f'http://127.0.0.1:{api_port}'
    assert env['VITE_ADMIN_API_BASE_URL'] == 'http://127.0.0.1:8302'
    assert env['VITE_CANVAS_APP_URL'] == 'http://127.0.0.1:5277'
    assert 'PROVIDER_SECRET' not in env
    assert env['PATH'].startswith('/node24/bin' + os.pathsep)
