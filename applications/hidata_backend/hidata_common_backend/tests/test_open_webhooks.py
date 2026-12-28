import base64
import hashlib
import hmac
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from cryptography.fernet import Fernet
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.tests.test_open_platform_api import auth, environment, make_app
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask, GenerateTaskOutput
from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import OpenWebhookConfig, OpenWebhookDelivery
from applications.hidata_backend.hidata_common_backend.src.service import open_webhook_service as hooks
from applications.hidata_backend.hidata_common_backend.src.service import open_webhook_transport as transport


DESTINATION = "https://receiver.example.test/hidata"
PUBLIC = "/api/open/v1/generations"


@pytest.fixture
def configured(environment, monkeypatch):
    env = environment
    path, key = make_app(env, "webhook owner")
    path += "/webhook"
    monkeypatch.setenv("HIDATA_WEBHOOK_MASTER_KEY", Fernet.generate_key().decode())
    monkeypatch.setattr(transport, "resolve_address", lambda *_: "93.184.216.34")
    initial = env.client.get(path).json()
    assert initial == {"url": None, "enabled": False, "version": 0, "updated_at": None}
    issue = env.client.put(path, json={"url": DESTINATION, "enabled": True})
    assert issue.status_code == 200, issue.text
    assert "no-store" in issue.headers["cache-control"]
    secret = issue.json()["secret"]
    assert secret.startswith("whsec_") and "secret" not in env.client.get(path).json()
    persisted = OpenWebhookConfig.objects.get().encrypted_key
    assert secret not in persisted and secret[6:] not in persisted
    return env, path, key, secret


def submit(env, key, identifier):
    response = env.external.post(PUBLIC, json={"model": "image-v1", "prompt": "私有提示"},
                                 headers={**auth(key), "Idempotency-Key": identifier})
    assert response.status_code == 202, response.text
    return GenerateTask.objects.get(task_id=response.json()["task_id"])


def finish(task, state):
    task.status = state
    task.finished_at = timezone.now()
    task.error_message = "private upstream failure"
    task.save(update_fields=["status", "finished_at", "error_message"])


def verify(secret, headers, raw):
    key = base64.b64decode(secret.removeprefix("whsec_"))
    message = (headers["webhook-id"] + "." + headers["webhook-timestamp"] + ".").encode() + raw
    expected = "v1," + base64.b64encode(hmac.new(key, message, hashlib.sha256).digest()).decode()
    return hmac.compare_digest(expected, headers["webhook-signature"])


@pytest.mark.parametrize(("terminal", "public_state"), [("success", "succeeded"), ("failed", "failed"), ("cancelled", "cancelled")])
def test_terminal_event_payload_snapshot_and_single_settlement(configured, monkeypatch, terminal, public_state):
    env, path, key, original_secret = configured
    task = submit(env, key, "snapshot-request")
    assert submit(env, key, "snapshot-request").pk == task.pk
    assert len(env.sent) == PointTransaction.objects.count() == OpenWebhookDelivery.objects.count() == 1
    assert env.client.get(path + "/deliveries").json()["total"] == 0
    new_url = "https://changed.example.test/receiver"
    assert env.client.put(path, json={"url": new_url, "enabled": True}).json()["version"] == 2
    rotation = env.client.post(path + "/rotate").json()
    assert rotation["version"] == 3 and rotation["secret"] != original_secret
    finish(task, terminal)
    if terminal == "success":
        for order in range(2):
            asset = File.objects.create(user=env.user, file_name="result.png", file_type="image", mime_type="image/png",
                                        storage_path=f"hidata_ai/users/{env.user.pk}/images/{order:032x}.png")
            GenerateTaskOutput.objects.create(task=task, file=asset, user=env.user, output_type="image", sort_order=order)
    messages = []
    hooks.sweep(lambda *message: messages.append(message))
    hooks.sweep(lambda *message: messages.append(message))
    assert len(messages) == 1
    sent = []
    monkeypatch.setattr(transport, "post", lambda *args: sent.append(args) or 204)
    hooks.deliver(*messages[0])
    hooks.deliver(*messages[0])
    assert len(sent) == 1
    destination, raw, headers = sent[0]
    assert destination == DESTINATION and verify(original_secret, headers, raw) and not verify(rotation["secret"], headers, raw)
    body = json.loads(raw)
    assert body["event_id"] == headers["webhook-id"] == messages[0][0]
    assert body["type"] == "generation." + public_state and body["data"]["status"] == public_state
    assert set(body["data"]) == {"task_id", "model", "status", "quoted_points", "charged_points", "outputs"}
    assert all(output["url"].startswith(PUBLIC + "/" + task.task_id + "/outputs/") for output in body["data"]["outputs"])
    assert len(body["data"]["outputs"]) == (2 if terminal == "success" else 0)
    assert b"upstream" not in raw and key["secret"].encode() not in raw and task.prompt.encode() not in raw
    desc = env.client.get(path + "/deliveries").json()
    assert desc["total"] == 1
    entry = desc["items"][0]
    assert (entry["status"], entry["attempts"], entry["config_version"], entry["http_status"]) == ("delivered", 1, 1, 204)
    assert env.client.post(path + "/deliveries/" + body["event_id"] + "/retry").status_code == 409
    assert len(env.sent) == PointTransaction.objects.count() == 1
    assert submit(env, key, "after-rotation").pk != task.pk
    assert OpenWebhookDelivery.objects.filter(config__version=3).count() == 1


def test_five_retries_and_manual_retry_keep_event_and_old_key(configured, monkeypatch):
    env, path, key, secret = configured
    other_path, _ = make_app(env, "another application")
    task = submit(env, key, "retry-request")
    finish(task, "failed")
    captured = []
    clock = iter(range(1777770000, 1777770120))
    monkeypatch.setattr(hooks, "unix_time", lambda: next(clock))
    monkeypatch.setattr(transport, "post", lambda url, raw, headers: captured.append((raw, headers)) or 503)
    for attempt in range(1, 6):
        hooks.sweep(hooks.deliver)
        event = OpenWebhookDelivery.objects.get()
        assert event.attempts == attempt
        if attempt < 5:
            assert event.status == "retrying" and event.last_error == "http_error"
            remaining = (event.next_attempt_at - timezone.now()).total_seconds()
            assert abs(remaining - hooks.BACKOFF_SECONDS[attempt - 1]) < 2
            OpenWebhookDelivery.objects.update(next_attempt_at=timezone.now())
    assert event.status == "failed" and event.next_attempt_at is None
    assert len({raw for raw, _ in captured}) == 1
    assert len({headers["webhook-timestamp"] for _, headers in captured}) == 5
    assert all(verify(secret, headers, raw) for raw, headers in captured)
    retry = "/deliveries/" + str(event.id) + "/retry"
    assert env.client.post(other_path + "/webhook" + retry).status_code == 404
    assert env.client.get(other_path + "/webhook/deliveries").json()["total"] == 0
    env.client.put(path, json={"url": "https://new.example.test/hook", "enabled": True})
    assert env.client.post(path + retry).status_code == 409
    env.client.put(path, json={"url": DESTINATION, "enabled": True})
    assert env.client.post(path + retry).status_code == 200
    assert env.client.post(path + retry).status_code == 409
    monkeypatch.setattr(transport, "post", lambda url, raw, headers: 200 if verify(secret, headers, raw) else 401)
    hooks.sweep(hooks.deliver)
    event.refresh_from_db()
    assert event.status == "delivered" and (event.attempts, event.manual_retries) == (6, 1)
    assert len(env.sent) == PointTransaction.objects.count() == 1


def test_disable_fences_old_messages_and_leases_recover_without_resubmission(configured, monkeypatch):
    env, path, key, secret = configured
    old_task = submit(env, key, "before-disable")
    finish(old_task, "success")
    messages = []
    hooks.sweep(lambda *args: messages.append(args))
    assert env.client.put(path, json={"url": DESTINATION, "enabled": False}).status_code == 200
    disabled_task = submit(env, key, "while-disabled")
    finish(disabled_task, "success")
    assert env.client.put(path, json={"url": DESTINATION, "enabled": True}).status_code == 200
    monkeypatch.setattr(transport, "post", lambda *args: pytest.fail("cancelled or stale callback was sent"))
    hooks.deliver(*messages[0])
    assert OpenWebhookDelivery.objects.get().status == "cancelled"
    another = submit(env, key, "after-enabled")
    finish(another, "failed")
    hooks.sweep(lambda *args: messages.append(args))
    event = OpenWebhookDelivery.objects.get(generation__task=another)
    # Simulate a lost broker message and an abandoned in-flight delivery separately.
    OpenWebhookDelivery.objects.filter(pk=event.pk).update(lease_until=timezone.now() - timedelta(seconds=10))
    hooks.sweep(lambda *args: messages.append(args))
    assert messages[1][0] == messages[2][0] and messages[1][1] != messages[2][1]
    hooks.deliver(*messages[1])
    assert hooks._claim(*messages[2])
    OpenWebhookDelivery.objects.filter(pk=event.pk).update(lease_until=timezone.now() - timedelta(minutes=2))
    hooks.sweep(lambda *args: messages.append(args))
    hooks.sweep(lambda *args: messages.append(args))
    assert len(messages) == 4
    monkeypatch.setattr(transport, "post", lambda *args: 204)
    hooks.deliver(*messages[3])
    event.refresh_from_db()
    assert event.status == "delivered" and event.attempts == 2
    assert OpenWebhookDelivery.objects.count() == 2 and len(env.sent) == PointTransaction.objects.count() == 3


@pytest.mark.parametrize("url", ["http://example.test/cb", "https://a:b@example.test/cb", "https://example.test:8443",
                                 "https://localhost/", "https://example.test/#fragment", "https://example.test/\nheader"])
def test_invalid_webhook_destination_syntax(url):
    with pytest.raises(transport.WebhookTransportError, match="invalid_destination"):
        transport.parse_url(url)


def test_transport_rechecks_dns_at_delivery_and_pins_tls_without_following_redirects(monkeypatch):
    answers = ["93.184.216.34", "127.0.0.1"]
    monkeypatch.setattr(transport.socket, "getaddrinfo", lambda *_args, **_kw: [(0, 0, 0, "", (ip, 443)) for ip in answers])
    pool = Mock()
    monkeypatch.setattr(transport.urllib3, "HTTPSConnectionPool", pool)
    with pytest.raises(transport.WebhookTransportError, match="invalid_destination"):
        transport.post(DESTINATION, b"{}", {})
    pool.assert_not_called()
    answers.pop()
    response = SimpleNamespace(status=302, close=Mock())
    pool.return_value.request.return_value = response
    signed = transport.signature_headers("demo", b"{}", bytes(range(32)), 1720000000)
    assert transport.post(DESTINATION + "?hook=1", b"{}", signed) == 302
    args, options = pool.call_args
    assert args == ("93.184.216.34",) and options["server_hostname"] == options["assert_hostname"] == "receiver.example.test"
    assert options["cert_reqs"] == "CERT_REQUIRED" and 0 < options["timeout"].total <= 10
    args, options = pool.return_value.request.call_args
    assert args == ("POST", "/hidata?hook=1") and not options["redirect"] and not options["retries"]
    assert options["preload_content"] is False and "Authorization" not in options["headers"]
    assert options["headers"]["Host"] == "receiver.example.test" and options["body"] == b"{}"
    response.close.assert_called_once()
    for denied in ("169.254.169.254", "10.0.0.1", "224.0.0.1", "::1", "::ffff:127.0.0.1", "64:ff9b::1", "2002::1"):
        assert not transport._public_address(denied)


def test_master_key_missing_csrf_and_celery_registration(environment, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.tasks.open_webhook_tasks import deliver_event, sweep_events
    from applications.hidata_backend.hidata_common_backend.src.config.celery_app import celery_app

    env = environment
    path, key = make_app(env, "app")
    path += "/webhook"
    body = {"url": DESTINATION, "enabled": True}
    monkeypatch.delenv("HIDATA_WEBHOOK_MASTER_KEY", raising=False)
    monkeypatch.setattr(transport, "resolve_address", lambda *_: "93.184.216.34")
    assert env.client.put(path, json=body).status_code == 503
    assert not OpenWebhookConfig.objects.exists()
    assert env.external.put(path, headers=auth(key), json=body).status_code == 401
    env.client.headers.pop("X-CSRF-Token")
    assert env.client.put(path, json=body).status_code == 403
    assert celery_app.conf.beat_schedule["deliver-open-webhooks"]["task"] == sweep_events.name
    routes = celery_app.conf.task_routes
    assert routes[deliver_event.name]["queue"] != routes[sweep_events.name]["queue"]
    assert routes[deliver_event.name]["queue"] != routes["hidata.generation.execute"]["queue"]
    assert deliver_event.soft_time_limit == 15 and deliver_event.time_limit < 45


def test_signature_matches_shared_sdk_utf8_vector():
    key = base64.b64decode("AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=")
    raw = '{"event_id":"evt_fixture","type":"generation.succeeded","data":{"task_id":"task-1","text":"中文"}}'.encode("utf-8")
    headers = transport.signature_headers("evt_fixture", raw, key, 1796256000)
    assert headers == {"webhook-id": "evt_fixture", "webhook-timestamp": "1796256000",
                       "webhook-signature": "v1,4y6/QB7Hf/IEELqgYlyMXGvBdlegjPwIvQx/olpendE="}


def test_disable_between_claim_and_http_prevents_callback(configured, monkeypatch):
    env, path, key, _ = configured
    task = submit(env, key, "disable-mid-claim")
    finish(task, "success")
    sign = transport.signature_headers

    def disable_then_sign(*args):
        assert env.client.put(path, json={"url": DESTINATION, "enabled": False}).status_code == 200
        return sign(*args)

    monkeypatch.setattr(transport, "signature_headers", disable_then_sign)
    monkeypatch.setattr(transport, "post", lambda *args: pytest.fail("revoked callback"))
    hooks.sweep(hooks.deliver)
    assert OpenWebhookDelivery.objects.get().status == "cancelled"


def test_outbox_failure_rolls_back_freeze_and_unsubscribed_tasks_are_not_backfilled(configured, monkeypatch):
    env, path, key, _ = configured
    fresh, another_key = make_app(env, "no webhook at acceptance")
    task = submit(env, another_key, "before-subscription")
    assert env.client.put(fresh + "/webhook", json={"url": DESTINATION, "enabled": True}).status_code == 200
    finish(task, "success")
    hooks.sweep(lambda *args: pytest.fail("unexpected historical event"))
    assert not OpenWebhookDelivery.objects.exists()
    fields = {"model": "image-v1", "prompt": "私有提示"}
    with monkeypatch.context() as patch:
        patch.setattr(OpenWebhookDelivery.objects, "create", Mock(side_effect=RuntimeError("simulated persistence failure")))
        result = env.external.post(PUBLIC, headers={**auth(key), "Idempotency-Key": "transactional"}, json=fields)
    assert result.status_code == 500
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == len(env.sent) == 1
    submit(env, key, "transactional")
    assert OpenWebhookDelivery.objects.count() == 1
    assert GenerateTask.objects.count() == PointTransaction.objects.count() == len(env.sent) == 2
