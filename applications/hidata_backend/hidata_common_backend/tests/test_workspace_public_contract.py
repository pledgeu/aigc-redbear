"""Keep browser workspace calls registered in both candidate and legacy runtimes."""
import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from applications.hidata_backend.hidata_common_backend.src.main import app


def required_operations():
    root = Path(__file__).resolve().parents[4]
    module = ast.parse((root / 'scripts/local_dev.py').read_text())
    for node in module.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'REQUIRED_COMMON_OPERATIONS' for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError('Missing workspace API manifest')


def test_all_workspace_operations_are_registered():
    paths = app.openapi()['paths']
    operations = required_operations()
    assert len(operations) == 24
    assert [operation for operation in operations if operation.split()[0].lower() not in paths.get(operation.split()[1], {})] == []


@pytest.mark.parametrize('path', ['/api/referral/me', '/api/referral/personal/summary', '/api/referral/personal/coupons',
                                  '/api/group/me', '/api/billing/points/batches', '/api/support/tickets',
                                  '/api/upload/model-content/1', '/api/upload/media-content?url=/api/upload/content/1',
                                  '/api/upload/thumbnail?url=/api/upload/content/1',
                                  '/api/upload/image-content?url=/api/upload/content/1',
                                  '/api/upload/download-url?url=/api/upload/content/1'])
def test_private_workspace_reads_require_authentication(path):
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get(path)
    client.close()
    assert response.status_code in (401, 403), response.text
