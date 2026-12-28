"""Explicit local-only smoke check, separate from the repository's offline pytest suite."""
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import sys
import tempfile
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('hidata_local_dev', Path(__file__).parents[1] / 'scripts/local_dev.py')
dev = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dev)

def configuration(root):
    return {'root': str(root), 'environments': {'backend': {'APP_ENV': 'development'}}}


def cold_start_smoke(tmp_path):
    # Real Uvicorn startup, isolated from existing services, databases and queues.
    (tmp_path / 'qa_app.py').write_text('from fastapi import FastAPI\napp = FastAPI()\n@app.get("/health")\ndef health():\n    return {"status": "ok"}\n')
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1', 0))
        port = reservation.getsockname()[1]
    service = ('qa-backend', port, '/health', '.', 'qa_app:app')
    registry = tmp_path / 'processes.json'
    with patch.object(dev, 'ROOT', tmp_path), patch.object(dev, 'RUNTIME', tmp_path), \
            patch.object(dev, 'REGISTRY', registry), patch.object(dev, 'SERVICES', [service]), \
            patch.object(dev, 'load_configuration', return_value=configuration(tmp_path)), \
            patch.object(dev, 'python_executable', return_value=sys.executable), \
            patch.object(dev, 'node_executable', return_value='/node24/bin/node'), \
            patch.object(dev, 'probe_redis', return_value=True):
        try:
            dev.start_suite()
            pid = json.loads(registry.read_text())[0]['pid']
            assert dev.healthy(service)
            assert os.getsid(pid) == pid
            dev.start_suite()
            assert json.loads(registry.read_text())[0]['pid'] == pid
        finally:
            if registry.exists():
                for pid in {row['pid'] for row in json.loads(registry.read_text())}:
                    os.kill(pid, signal.SIGTERM)
                    os.waitpid(pid, 0)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='hidata-launch-qa-') as directory:
        cold_start_smoke(Path(directory).resolve())
    print('Cold start, detached process, health check and PID reuse: passed')
