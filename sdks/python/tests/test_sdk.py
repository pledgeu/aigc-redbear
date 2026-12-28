"""Exercise the wire protocol against a real loopback HTTP server. No supplier calls."""
import base64
import hashlib
import hmac
import json
import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import format_datetime
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest

from hidata import (ApiError, Client, GenerationError, ProtocolError, TransportError, WaitTimeout,
                    WebhookVerificationError, verify_webhook)
from hidata.client import _retry_after

BASE = "/api/open/v1"
MEDIA = b"demo media content"
ID = "GT-demo"
PATH = BASE + "/generations/" + ID
OUTPUT = {"file_id": 7, "type": "image", "url": PATH + "/outputs/7"}


@pytest.fixture
def offline_services(monkeypatch):
    # Override the repository's network-denial fixture only for loopback sockets.
    original = socket.socket.connect
    def connect(sock, address):
        assert address[0] in ("127.0.0.1", "::1")
        return original(sock, address)
    monkeypatch.setattr(socket.socket, "connect", connect)


def task(status):
    return {"task_id": ID, "status": status, "status_url": PATH, "outputs": [OUTPUT] if status == "succeeded" else []}


@contextmanager
def local_api():
    state = SimpleNamespace(seen=[], replies={}, jobs={}, mode="", polls=0, output=MEDIA)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def reply(self, status, data, headers=None):
            if isinstance(data, dict):
                payload = json.dumps(data).encode()
                mime = "application/json"
            else:
                payload, mime = data, "application/octet-stream"
            self.send_response(status)
            headers = dict(headers or {})
            headers.setdefault("Content-Length", str(len(payload)))
            for key, val in headers.items():
                self.send_header(key, val)
            self.send_header("Content-Type", mime)
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass
        def do_POST(self):
            data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            state.seen.append((self.path, self.headers, data))
            if self.path.endswith("/generations"):
                key = self.headers["Idempotency-Key"]
                state.jobs.setdefault(key, json.loads(data))
                if len(state.seen) == 1 and state.mode == "disconnected":
                    self.close_connection = True
                    return
            queued = state.replies.get(self.path)
            if queued:
                return self.reply(*queued.pop(0))
            if self.path.endswith("/files"):
                return self.reply(201, {"file_id": 12, "type": "image"})
            if self.path.endswith("/quotes"):
                return self.reply(200, {"quoted_points": 2, "expires_at": "2026-12-04T00:00:00Z"})
            return self.reply(202, task("queued"))
        def do_GET(self):
            state.seen.append((self.path, self.headers, None))
            queued = state.replies.get(self.path)
            if queued:
                return self.reply(*queued.pop(0))
            if self.path == PATH:
                if state.mode == "slow-headers":
                    time.sleep(.15)
                state.polls += 1
                return self.reply(200, task("running" if state.polls == 1 else "succeeded"))
            if self.path == OUTPUT["url"]:
                if state.mode == "slow-body":
                    self.send_response(200)
                    self.send_header("Content-Length", "8")
                    self.end_headers()
                    try:
                        for _ in range(8):
                            self.wfile.write(b"x")
                            self.wfile.flush()
                            time.sleep(.025)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                    return
                return self.reply(200, state.output)
            if self.path.startswith(BASE + "/generations?"):
                return self.reply(200, {"items": [task("succeeded")], "total": 1})
            if self.path == BASE + "/models":
                return self.reply(200, {"items": [{"id": "demo-model"}]})
            return self.reply(200, {"id": "demo-model"})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=lambda: httpd.serve_forever(poll_interval=.02), daemon=True)
    thread.start()
    try:
        yield state, f"http://127.0.0.1:{httpd.server_port}"
    finally:
        httpd.shutdown()
        thread.join()
        httpd.server_close()


def test_wire_media_lifecycle_and_legacy_image(tmp_path):
    with local_api() as (api, origin), Client("fixture-key", origin + BASE) as client:
        assert client.models()["items"][0]["id"] == "demo-model"
        assert client.get_model("demo-model")["id"] == "demo-model"
        frame = tmp_path / "frame.png"
        frame.write_bytes(b"image fixture")
        assert client.upload_file(frame)["file_id"] == 12
        _, headers, content = api.seen[-1]
        assert 'multipart/form-data; boundary=' in headers["Content-Type"]
        assert b'name="file"; filename="frame.png"' in content and b'image fixture' in content
        for model, extra in (("image-v1", {}), ("voice-v1", {"parameters": {"sample_rate": 24000}}),
                             ("video-v1", {"input_files": [{"file_id": 12, "role": "first_frame"}], "max_points": 20})):
            assert client.quote(model, "测试", **extra)["quoted_points"] == 2
            queued = client.generate(model, "测试", **extra)
            actual = json.loads(api.seen[-1][2])
            assert actual == {"model": model, "prompt": "测试", **extra}
            done = client.wait(queued, timeout=1, poll_interval=.001)
            output_file = client.download_output(done["outputs"][0], tmp_path / model)
            assert output_file.read_bytes() == MEDIA
        assert client.get_generation(ID)["task_id"] == ID
        assert client.list_generations(model="video-v1", status="succeeded")["total"] == 1
        assert all(request[1]["Authorization"] == "Bearer fixture-key" for request in api.seen)
        assert len(api.jobs) == 3


@pytest.mark.parametrize("failure", ["disconnected", 429, 502, 503, 504])
def test_retry_preserves_exact_key_body_and_one_job(failure):
    with local_api() as (api, origin), Client("demo", origin) as client:
        if failure == "disconnected":
            api.mode = failure
        else:
            api.replies[BASE + "/generations"] = [(failure, {}, {"Retry-After": "0"})]
        client.generate("model-v1", "汉字", input_files=[], max_points=5)
        assert len(api.seen) == 2 and len(api.jobs) == 1
        first, second = api.seen
        assert first[2] == second[2]
        assert first[1]["Idempotency-Key"] == second[1]["Idempotency-Key"]


@pytest.mark.parametrize("reply", [b"{", b'{"task_id":"GT-demo","status":[]}'])
def test_generation_protocol_error_preserves_submission_key(monkeypatch, reply):
    keys = []
    def respond(request):
        keys.append(request.headers["Idempotency-Key"])
        return httpx.Response(202, content=reply)

    monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)))
    with Client("demo", "https://api.example.invalid") as client:
        with pytest.raises(ProtocolError) as failure:
            client.generate("image-v1", "demo")
        assert keys == [failure.value.idempotency_key]


def test_wait_respects_first_poll_interval_and_server_hint(monkeypatch):
    def respond(request):
        assert request.url.path == PATH
        return httpx.Response(200, json=task("succeeded"))

    monkeypatch.setattr(httpx, "AsyncClient", partial(httpx.AsyncClient, transport=httpx.MockTransport(respond)))
    with Client("demo", "https://api.example.invalid") as client:
        for hint, interval in ((None, 10), (2, 10), (5, 1)):
            pending = client._check_task(task("queued"), hint)
            with pytest.raises(WaitTimeout):
                client.wait(pending, timeout=3, poll_interval=interval)
        assert client.wait(ID, timeout=3, poll_interval=10)["status"] == "succeeded"


def test_upload_and_permanent_errors_are_not_retried(tmp_path):
    with local_api() as (api, origin), Client("demo", origin) as client:
        dest = tmp_path / "a.png"
        dest.write_bytes(b"fixture")
        api.replies[BASE+"/files"] = [(503, {}, {"Retry-After": "2"})]
        with pytest.raises(ApiError) as failure:
            client.upload_file(dest)
        assert failure.value.retry_after == 2
        api.replies[BASE+"/generations"] = [(409, {"error":{"code":"idempotency_conflict","message":"conflict","request_id":"r1"}})]
        with pytest.raises(ApiError) as failure:
            client.generate("model-v1", "p", idempotency_key="fixed-request-key")
        assert (failure.value.code, failure.value.request_id, failure.value.idempotency_key) == ("idempotency_conflict", "r1", "fixed-request-key")
        assert len(api.seen) == 2


def test_failed_cancelled_and_retry_after_deadlines():
    with local_api() as (api, origin), Client("demo", origin) as client:
        for status in ("failed","cancelled"):
            api.replies[PATH] = [(200, task(status))]
            with pytest.raises(GenerationError) as error:
                client.wait(ID, timeout=1)
            assert error.value.task["status"] == status
        for when in ("10", format_datetime(datetime.fromtimestamp(time.time()+15, tz=timezone.utc), usegmt=True)):
            api.replies[PATH] = [(429, {}, {"Retry-After": when})]
            with pytest.raises(WaitTimeout):
                client.wait(ID, timeout=.1)
            assert _retry_after(when) > 8
        api.replies[BASE+"/generations"] = [(202, task("queued"), {"Retry-After": "20"})]
        pending = client.generate("image-v1", "prompt")
        count = len(api.seen)
        with pytest.raises(WaitTimeout):
            client.wait(pending, timeout=.05)
        assert len(api.seen) == count


def test_refuses_untrusted_destinations_cross_origin_redirect_and_truncated_file(tmp_path):
    with local_api() as (api, origin), local_api() as (other, external), Client("private-key", origin, max_retries=0) as client:
        dest = tmp_path / "existing.mp4"
        dest.write_bytes(b"keep me")
        for url in (external + OUTPUT["url"], "//example.invalid" + OUTPUT["url"], BASE+"/models",
                    BASE+"/generations/../outputs/7", OUTPUT["url"]+"?foo", BASE+"/generations/%2f/outputs/7"):
            with pytest.raises(ProtocolError):
                client.download_output(url, dest)
        with pytest.raises(ProtocolError):
            client.wait({**task("running"),"status_url":external + PATH})
        assert api.seen == [] and other.seen == []
        api.replies[OUTPUT["url"]] = [(307, b"", {"Location": external + OUTPUT["url"]})]
        with pytest.raises(ApiError) as error:
            client.download_output(OUTPUT, dest)
        assert error.value.status_code == 307 and other.seen == []
        api.replies[OUTPUT["url"]] = [(200, b"partial", {"Content-Length":"100"})]
        with pytest.raises((TransportError, ProtocolError)):
            client.download_output(OUTPUT, dest)
        assert dest.read_bytes() == b"keep me" and list(tmp_path.iterdir()) == [dest]
        assert client.download_output(origin+OUTPUT["url"],dest).read_bytes() == MEDIA


def test_verify_raw_body_timestamp_and_rotated_signatures():
    raw = '{"event_id":"event-a", "name":"音乐"}'.encode()
    before, key = b"O"*32, b"N"*32
    prefix = lambda k: "whsec_" + base64.b64encode(k).decode()
    proof = base64.b64encode(hmac.digest(key, b"event-a.1000."+raw, "sha256")).decode()
    headers = {"Webhook-Id":"event-a", "Webhook-Timestamp":"1000", "Webhook-Signature":"v1,INVALID v2,ignore v1,"+proof}
    assert verify_webhook(raw,headers,[prefix(before),prefix(key)],now=1010)["event_id"] == "event-a"
    for changed, now in ((raw+b" ",1010), (raw,1400), (raw,600)):
        with pytest.raises(WebhookVerificationError):
            Client.verify_webhook(changed,headers,prefix(key),now=now)


def test_http_read_deadline_and_explicit_retry_key():
    with local_api() as (api, origin), Client("demo", origin, timeout=10) as client:
        api.mode = "slow-headers"
        start = time.monotonic()
        with pytest.raises(WaitTimeout):
            client.wait(ID, timeout=.03)
        assert time.monotonic() - start < .14
        api.replies[BASE+"/generations"] = [(503, {}, {"Retry-After":"0"})] * 3
        with pytest.raises(ApiError) as error:
            client.generate("m", "p", idempotency_key="key-chosen-by-caller")
        posts = [event for event in api.seen if event[0] == BASE+"/generations"]
        assert len(posts) == 3 and error.value.idempotency_key == "key-chosen-by-caller"
        assert {event[1]["Idempotency-Key"] for event in posts} == {"key-chosen-by-caller"}


def test_correctly_signed_mismatched_event_id_is_rejected():
    raw = b'{"event_id":"different"}'
    key = bytes(range(32))
    proof = base64.b64encode(hmac.digest(key,b"event-a.1000."+raw,"sha256")).decode()
    headers = {"webhook-id":"event-a", "webhook-timestamp":"1000", "webhook-signature":"v1,"+proof}
    with pytest.raises(WebhookVerificationError):
        verify_webhook(raw, headers, "whsec_"+base64.b64encode(key).decode(), now=1000)


def test_streaming_deadline_preserves_previous_destination(tmp_path):
    with local_api() as (api, origin), Client("demo", origin, timeout=.07) as client:
        api.mode = "slow-body"
        dest = tmp_path / "existing.mp4"
        dest.write_bytes(b"original")
        with pytest.raises(WaitTimeout):
            client.download_output(OUTPUT,dest)
        assert dest.read_bytes() == b"original" and list(tmp_path.iterdir()) == [dest]


def test_default_json_deadline_includes_backoff_and_exposes_submission_key():
    with local_api() as (api, origin), Client("demo", origin, timeout=.08) as client:
        api.replies[BASE+"/generations"] = [(503, {}, {"Retry-After":"1"})]
        with pytest.raises(WaitTimeout) as info:
            client.generate("image-v1", "demo")
        assert info.value.idempotency_key == api.seen[0][1]["Idempotency-Key"]
        assert len(api.seen) == 1


def test_shared_webhook_signature_vector():
    raw = '{"event_id":"evt_fixture","type":"generation.succeeded","data":{"task_id":"task-1","text":"中文"}}'.encode()
    headers = {"webhook-id":"evt_fixture", "webhook-timestamp":"1796256000",
               "webhook-signature":"v1,4y6/QB7Hf/IEELqgYlyMXGvBdlegjPwIvQx/olpendE="}
    secret = "whsec_AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8="
    assert verify_webhook(raw, headers, secret, now=1796256000)["data"]["text"] == "中文"


def test_wait_retains_all_tracks_and_rejects_server_supplied_cross_task_output():
    with local_api() as (api, origin), Client("demo-key", origin) as client:
        tracks = [{**OUTPUT, "type":"audio"}, {"file_id":8, "type":"audio","url":PATH+"/outputs/8"}]
        api.replies[PATH] = [(200, {**task("succeeded"), "outputs":tracks})]
        assert client.wait(ID)["outputs"] == tracks
        injected = {**OUTPUT, "url": BASE+"/generations/another-task/outputs/7"}
        api.replies[PATH] = [(200, {**task("succeeded"), "outputs":[injected]})]
        with pytest.raises(ProtocolError):
            client.get_generation(ID)
        assert len(api.seen) == 2
