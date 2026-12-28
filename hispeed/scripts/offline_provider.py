"""Test entrypoint ONLY: deterministic upstream for verify_generation.py; never normal startup."""
import base64
from io import BytesIO
from PIL import Image
from applications.hidata_aiend.src.main import app
from applications.hidata_aiend.src.controller import open_image_controller


def upstream(connection, action, payload=None):
    if connection.base_url != 'https://offline-smoke.example.com/v1' or connection.upstream_model != 'offline-smoke-image':
        raise RuntimeError('Offline verifier rejects all non-fixture supplier connections')
    if action == 'probe':
        return [{'id': 'offline-smoke-image'}]
    output = BytesIO()
    Image.new('RGB', (32, 32), (110, 190, 40)).save(output, format='PNG')
    return [{'b64_json': base64.b64encode(output.getvalue()).decode()}]


open_image_controller._request = upstream
