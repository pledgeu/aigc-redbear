"""Exercise the actual HTTP upload, including a slow-reading upstream."""
import base64
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from applications.hidata_aiend.src.provider.apiyi.apiyi_image import ApiyiImage
from applications.hidata_aiend.src.schema.image_schema import ImageGenerateRequest
from applications.hidata_aiend.tests.provider.test_apiyi_image import context

_socket_connect = socket.socket.connect

def test_image_edit_upload_has_its_own_timeout(monkeypatch):
    # Scale the production 10s connect / slower upload to milliseconds. The
    # reference exceeds the TCP send buffer; a server that pauses reads must
    # not turn a connected, still-uploading edit into an unknown paid task.
    received = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            time.sleep(0.3)
            remaining = int(self.headers['Content-Length'])
            total = remaining
            while remaining:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    return
                remaining -= len(chunk)
            received.append(total)
            body = json.dumps({'data': [{'b64_json': base64.b64encode(b'image').decode()}]}).encode()
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    def connect_local(sock, address):
        assert address == ('127.0.0.1', server.server_port), 'Only the test server is allowed'
        return _socket_connect(sock, address)
    monkeypatch.setattr(socket.socket, 'connect', connect_local)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    monkeypatch.setenv('NO_PROXY', '127.0.0.1')
    monkeypatch.setattr(ApiyiImage, 'CONNECT_TIMEOUT', 0.05, raising=False)
    monkeypatch.setattr(ApiyiImage, 'WRITE_TIMEOUT', 2, raising=False)
    monkeypatch.setattr(ApiyiImage, 'READ_TIMEOUT', 2, raising=False)
    monkeypatch.setattr(ApiyiImage, 'connection_config', staticmethod(
        lambda: (f'http://127.0.0.1:{server.server_port}', 'test-key')))
    monkeypatch.setattr(ApiyiImage, 'reference', lambda *args: ('ref.png', b'x' * (16 * 1024 * 1024), 'image/png'))
    # The old requests transport only has connect/read; its connect timeout
    # also governs socket writes. Keep that implementation under the same
    # scaled connect budget while reproducing the regression before the fix.
    original_post = requests.post
    def scaled_post(*args, **kwargs):
        kwargs['timeout'] = (ApiyiImage.CONNECT_TIMEOUT, ApiyiImage.READ_TIMEOUT)
        return original_post(*args, **kwargs)
    monkeypatch.setattr(requests, 'post', scaled_post)
    code = 'gpt-image-2-5-image-edit'
    try:
        result = ApiyiImage().generate(ImageGenerateRequest(
            model=code, prompt='edit', images=['https://storage.example/ref.png']), context(code))
        assert result.images
        assert len(received) == 1
        assert received[0] > 16 * 1024 * 1024
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=2)
