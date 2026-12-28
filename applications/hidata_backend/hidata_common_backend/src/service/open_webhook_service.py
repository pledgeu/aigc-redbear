"""Application webhook configuration and durable delivery of terminal open-generation events."""
import base64
import json
import os
import secrets
import uuid
from datetime import timedelta
from time import time as unix_time

from billiard.exceptions import SoftTimeLimitExceeded
from cryptography.fernet import Fernet, InvalidToken
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from ..model.open_platform_model import OpenApplication
from ..model.open_webhook_model import OpenWebhookConfig, OpenWebhookDelivery
from . import open_webhook_transport as transport
from .open_platform_service import OpenError, STATUSES, _output_files, _text_outputs, missing


MAX_ATTEMPTS = 5
BACKOFF_SECONDS = (60, 300, 1800, 7200)
DISPATCH_LEASE_SECONDS = 600
DISPATCH_WINDOW = 16
TERMINAL = ("success", "failed", "cancelled")
UNFINISHED = ("awaiting", "pending", "queued", "delivering", "retrying")


def _cipher():
    try:
        return Fernet(os.environ.get("HIDATA_WEBHOOK_MASTER_KEY", ""))
    except (ValueError, TypeError):
        raise OpenError(503, "webhook_key_unavailable", "回调签名密钥暂不可用") from None


def _config_view(config):
    if not config:
        return {"enabled": False, "url": None, "version": 0, "updated_at": None}
    return {"enabled": config.enabled, "url": config.url, "version": config.version, "updated_at": config.updated_at}


def _latest(app_id):
    return OpenWebhookConfig.objects.filter(application_id=app_id).order_by("-version").first()


def configuration(caller):
    return _config_view(_latest(caller.app_id))


def _lock_app(app_id):
    # A non-key lock is compatible with FK checks of parallel generation inserts.
    return OpenApplication.objects.select_for_update(no_key=True).get(pk=app_id)


def configure(caller, url=None, enabled=None, *, rotate=False):
    if not rotate:
        try:
            parsed = transport.parse_url(url)
            if enabled:
                transport.resolve_address(parsed.hostname)
        except transport.WebhookTransportError as exc:
            if str(exc) == "dns_unavailable":
                raise OpenError(503, "webhook_dns_unavailable", "暂时无法解析回调地址", retryable=True) from None
            raise OpenError(422, "invalid_webhook_url", "回调地址必须是可访问的公网 HTTPS 地址") from None
    with transaction.atomic():
        _lock_app(caller.app_id)
        current = _latest(caller.app_id)
        if rotate:
            if not current:
                raise OpenError(409, "webhook_not_configured", "请先配置回调地址")
            url, enabled = current.url, current.enabled
        if current and current.url == url and current.enabled == enabled and not rotate:
            return _config_view(current)
        secret = None
        if not current or rotate:
            key = secrets.token_bytes(32)
            encrypted = _cipher().encrypt(key).decode("ascii")
            secret = "whsec_" + base64.b64encode(key).decode("ascii")
        else:
            encrypted = current.encrypted_key
        config = OpenWebhookConfig.objects.create(application_id=caller.app_id, version=1 if not current else current.version + 1,
                                                  url=url, enabled=enabled, encrypted_key=encrypted)
        if not enabled:
            OpenWebhookDelivery.objects.filter(config__application_id=caller.app_id, status__in=(*UNFINISHED, "failed")).update(
                status="cancelled", next_attempt_at=None, lease_token=None, lease_until=None, last_error="webhook_disabled")
        response = _config_view(config)
        if secret:
            response["secret"] = secret
        return response


def reserve(generation):
    """Reserve a unique subscription in the paid task's own transaction; no network access."""
    _lock_app(generation.application_id)
    config = _latest(generation.application_id)
    if config and config.enabled:
        OpenWebhookDelivery.objects.create(generation=generation, config=config)


def _view(event):
    status = event.status
    if status == "queued":
        status = "retrying" if event.cycle_attempts else "pending"
    return {"event_id": event.id, "event_type": event.event_type, "task_id": event.generation.task.task_id,
            "status": status, "attempts": event.attempts, "config_version": event.config.version,
            "http_status": event.http_status, "last_error": event.last_error or None, "next_attempt_at": event.next_attempt_at,
            "created_at": event.created_at, "delivered_at": event.delivered_at}


def deliveries(caller, limit, offset):
    rows = OpenWebhookDelivery.objects.select_related("config", "generation__task").filter(
        config__application_id=caller.app_id, generation__application_id=caller.app_id).exclude(event_type="")
    return {"items": [_view(event) for event in rows.order_by("-created_at", "-id")[offset:offset + limit]], "total": rows.count()}


@transaction.atomic
def retry(caller, event_id):
    _lock_app(caller.app_id)
    event = OpenWebhookDelivery.objects.select_for_update(of=("self",)).select_related("config", "generation__task").filter(
        pk=event_id, config__application_id=caller.app_id, generation__application_id=caller.app_id).exclude(event_type="").first()
    if not event:
        raise missing()
    config = _latest(caller.app_id)
    if event.status != "failed" or not config or not config.enabled or config.url != event.config.url:
        raise OpenError(409, "webhook_retry_unavailable", "仅可重试当前启用地址的失败事件")
    event.status, event.next_attempt_at, event.cycle_attempts = "retrying", timezone.now(), 0
    event.manual_retries += 1
    event.save(update_fields=["status", "next_attempt_at", "cycle_attempts", "manual_retries"])
    return _view(event)


@transaction.atomic
def _materialize(event_id):
    event = OpenWebhookDelivery.objects.select_for_update(of=("self",)).select_related("generation__task").filter(
        pk=event_id, status="awaiting", generation__task__status__in=TERMINAL).first()
    if not event:
        return
    gen = event.generation
    task = gen.task
    event.created_at = task.finished_at or timezone.now()
    state = STATUSES[task.status]
    event.event_type = "generation." + state
    # Only committed successful artifacts are visible. Reuse the public read endpoint's ownership query.
    outputs = _output_files([gen], task).get(task.pk, [])
    data = {"task_id": task.task_id, "model": gen.public_model, "status": state,
            "quoted_points": task.quoted_point, "charged_points": task.cost_point,
            "outputs": [{"file_id": pk, "type": kind, "url": f"/api/open/v1/generations/{task.task_id}/outputs/{pk}"}
                        for pk, kind in outputs]}
    text = _text_outputs(task, task.user_id)
    if text:
        data["text_outputs"] = text
    event.payload = json.dumps({"event_id": str(event.id), "type": event.event_type,
                                "created_at": event.created_at.isoformat(), "data": data},
                               ensure_ascii=False, separators=(",", ":"))
    event.status, event.next_attempt_at = "pending", timezone.now()
    event.save(update_fields=["created_at", "event_type", "payload", "status", "next_attempt_at"])


def _due(now):
    return (Q(status__in=("pending", "retrying"), next_attempt_at__lte=now)
            | Q(status__in=("queued", "delivering"), lease_until__lte=now))


@transaction.atomic
def _queue(event_id):
    now = timezone.now()
    event = OpenWebhookDelivery.objects.select_for_update().filter(_due(now), pk=event_id).first()
    if not event:
        return None
    if event.cycle_attempts >= MAX_ATTEMPTS:
        event.status, event.last_error = "failed", "worker_interrupted"
        event.lease_token, event.lease_until, event.next_attempt_at = None, None, None
        event.save(update_fields=["status", "last_error", "lease_token", "lease_until", "next_attempt_at"])
        return None
    if event.status == "delivering":
        event.status, event.last_error = "retrying", "worker_interrupted"
        event.next_attempt_at = event.lease_until + timedelta(seconds=BACKOFF_SECONDS[event.cycle_attempts - 1])
        event.lease_token, event.lease_until = None, None
        event.save(update_fields=["status", "last_error", "next_attempt_at", "lease_token", "lease_until"])
        return None
    event.status = "queued"
    event.lease_token, event.lease_until = uuid.uuid4(), now + timedelta(seconds=DISPATCH_LEASE_SECONDS)
    event.next_attempt_at = None
    event.save(update_fields=["status", "lease_token", "lease_until", "next_attempt_at"])
    return str(event.lease_token)


@transaction.atomic
def _reserve_batch(batch_size):
    # Concurrent beat/maintenance instances share one DB-wide dispatch window.
    # Release the lock before publishing to the broker and before any callback.
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(hashtext('hidata.open_webhook'), hashtext('dispatch'))")
            if not cursor.fetchone()[0]:
                return []
    now = timezone.now()
    active = OpenWebhookDelivery.objects.filter(status__in=("queued", "delivering"), lease_until__gt=now).count()
    available = max(0, min(batch_size, DISPATCH_WINDOW - active))
    due = OpenWebhookDelivery.objects.filter(_due(now))
    messages = []
    for event_id in list(due.order_by("created_at").values_list("pk", flat=True)[:available]):
        if token := _queue(event_id):
            messages.append((str(event_id), token))
    return messages


def sweep(publish, batch_size=100):
    terminal = OpenWebhookDelivery.objects.filter(status="awaiting", generation__task__status__in=TERMINAL)
    for event_id in list(terminal.order_by("created_at").values_list("pk", flat=True)[:batch_size]):
        _materialize(event_id)
    for message in _reserve_batch(batch_size):
        # Lost broker acknowledgements and unsent messages are recovered after the lease.
        publish(*message)


@transaction.atomic
def _claim(event_id, token):
    event = OpenWebhookDelivery.objects.select_for_update(of=("self",)).select_related("config").filter(
        pk=event_id, status="queued", lease_token=token, lease_until__gt=timezone.now()).first()
    if not event:
        return None
    event.status = "delivering"
    event.attempts += 1
    event.cycle_attempts += 1
    event.lease_until = timezone.now() + timedelta(seconds=45)
    event.save(update_fields=["status", "attempts", "cycle_attempts", "lease_until"])
    return event


def deliver(event_id, token):
    event = _claim(event_id, token)
    if not event:
        return
    body = event.payload.encode("utf-8")
    code, error = None, ""
    try:
        secret = _cipher().decrypt(event.config.encrypted_key.encode("ascii"))
        headers = transport.signature_headers(event.id, body, secret, unix_time())
        # A disable revokes the lease even after the worker claimed it. Check
        # immediately before the HTTP call; bytes already sent cannot be recalled.
        if not OpenWebhookDelivery.objects.filter(pk=event.pk, status="delivering", lease_token=token).exists():
            return
        code = transport.post(event.config.url, body, headers)
        if not 200 <= code < 300:
            error = "http_error"
    except (InvalidToken, OpenError):
        error = "signing_key_unavailable"
    except transport.WebhookTransportError as exc:
        error = str(exc) if str(exc) in {"invalid_destination", "dns_unavailable", "network_error"} else "network_error"
    except SoftTimeLimitExceeded:
        error = "network_timeout"
    now = timezone.now()
    next_attempt, delivered_at = None, None
    if not error:
        status, delivered_at = "delivered", now
    elif event.cycle_attempts >= MAX_ATTEMPTS:
        status = "failed"
    else:
        status = "retrying"
        next_attempt = now + timedelta(seconds=BACKOFF_SECONDS[event.cycle_attempts - 1])
    # A stale worker cannot overwrite a newer lease or a disable/cancellation.
    OpenWebhookDelivery.objects.filter(pk=event.pk, status="delivering", lease_token=token).update(
        status=status, next_attempt_at=next_attempt, delivered_at=delivered_at, lease_until=None, lease_token=None,
        http_status=code, last_error=error)
