"""Verify real local HTTP uploads and private previews without inference charges."""
import importlib
from io import BytesIO
import json
import os
import sys
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from PIL import Image

from runtime import ROOT, load_environment
sys.path.insert(0, str(ROOT))


def main():
    registry = json.loads((ROOT / '.runtime/processes.json').read_text())
    assert registry['root'] == str(ROOT), 'Use only the running standalone instance'
    os.environ.update(load_environment())
    assert os.environ['APP_ENV'] == 'development'
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django
    setup_django()
    for path in (ROOT / 'applications/hidata_backend/hidata_common_backend/src/model').glob('*.py'):
        importlib.import_module('applications.hidata_backend.hidata_common_backend.src.model.' + path.stem)
    from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import OpenApplicationFile
    from django.db import transaction
    from applications.hidata_backend.hidata_common_backend.src.service.open_local_storage import enabled, _path
    assert enabled(), 'This check requires standalone local storage'
    config = dotenv_values(ROOT / '.env')
    content = BytesIO()
    Image.new('RGB', (32, 32), (80, 120, 200)).save(content, 'PNG')
    raw = content.getvalue()
    filename = 'input-verification-' + uuid4().hex + '.png'
    created, key, app_path = [], None, None
    with httpx.Client(base_url='http://127.0.0.1:18573', timeout=30, trust_env=False) as client:
        def call(method, path, body=None):
            response = client.request(method, path, json=body,
                headers={'X-CSRF-Token': client.cookies.get(config.get('HISPEED_COOKIE_PREFIX', '') + 'csrf_token', '')})
            assert response.status_code < 400, (method, path, response.status_code)
            value = response.json()
            return value.get('data', value)
        try:
            user = call('POST', '/api/auth/login', {'account': config['HISPEED_ADMIN_ACCOUNT'],
                'password': config['HISPEED_ADMIN_PASSWORD']})['user']
            app_id = call('GET', '/api/developers/applications')['items'][0]['id']
            app_path = f'/api/developers/applications/{app_id}'
            key = call('POST', app_path + '/keys', {'name': 'input-upload-verification', 'spend_limit_cny': '0.01'})
            with httpx.Client(base_url='http://127.0.0.1:18573', timeout=30, trust_env=False,
                             headers={'Authorization': 'Bearer ' + key['secret']}) as api:
                ticket = api.post('/api/open/v1/files/uploads', json={
                    'filename': filename, 'size': len(raw), 'content_type': 'image/png'})
                assert ticket.status_code == 501
                uploaded = api.post('/api/open/v1/files', files={'file': (filename, raw, 'image/png')})
                assert uploaded.status_code == 201, uploaded.status_code
                file_id = uploaded.json()['file_id']
                created.append(file_id)
                public, console = f'/api/open/v1/files/{file_id}', f'{app_path}/files/{file_id}'
                assert api.get(public).json()['name'] == filename
                assert client.get(console).json()['name'] == filename
                for reader, url in [(api, public), (client, console)]:
                    result = reader.get(url + '/download')
                    assert result.status_code == 200 and result.content == raw
                    assert result.headers['cache-control'] == 'private, no-store'
                assert httpx.get('http://127.0.0.1:18573' + public + '/download', trust_env=False).status_code == 401
                record = File.objects.get(pk=file_id, user_id=user['id'])
                assert record.storage_type == 'local' and _path(record.storage_path).read_bytes() == raw
                result = {'status': 'passed', 'local_ticket_fallback': 501, 'multipart_upload': 201,
                    'input_bytes': len(raw), 'api_and_console_preview': True, 'anonymous_denied': True,
                    'real_supplier_requests': 0}
                (ROOT / '.runtime/input-upload-verification.json').write_text(json.dumps(result, indent=2) + '\n')
                print(json.dumps(result))
        finally:
            try:
                if key:
                    call('POST', app_path + '/keys/' + key['id'] + '/revoke', {})
                for record in File.objects.filter(pk__in=created):
                    assert record.original_name == filename and record.storage_type == 'local'
                    _path(record.storage_path).unlink(missing_ok=True)
                    with transaction.atomic():
                        OpenApplicationFile.objects.filter(file_id=record.pk).delete()
                        record.delete()
            finally:
                if client.cookies.get(config.get('HISPEED_COOKIE_PREFIX', '') + 'access_token'):
                    call('POST', '/api/auth/logout', {})
            print('Removed test files, revoked temporary key and logged out')


if __name__ == '__main__':
    main()
