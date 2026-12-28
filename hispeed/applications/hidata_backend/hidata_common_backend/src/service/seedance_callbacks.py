"""Per-task Ark notifications, delivered by the existing bounded webhook worker."""
import json
import logging
import os
import time
import uuid

from cryptography.fernet import InvalidToken
from django.db import transaction

from ..model.open_platform_model import OpenGeneration
from . import open_platform_service as native
from . import open_webhook_transport as transport
from .open_webhook_service import _cipher
from .seedance_service import render, ark_result

FIELD = "_seedance_callback"
TERMINAL_ATTEMPTS = {"succeeded": 3, "failed": 3, "expired": 1}
LEASE_SECONDS = 60
PREPARATION_BACKOFF = (60, 300)
logger = logging.getLogger(__name__)


def validate_destination(caller, url):
    if getattr(caller, "key_id", None) is None:
        raise native.OpenError(422, "invalid_callback", "逐任务回调需使用应用 API Key")
    try:
        parsed = transport.parse_url(url)
        transport.resolve_address(parsed.hostname)
    except transport.WebhookTransportError:
        raise native.OpenError(422, "invalid_callback", "callback_url 需为可解析的公网 HTTPS 地址") from None
    _cipher()


def reserve_callback(link, url):
    # This runs inside the acceptance transaction. No network call before commit.
    link.snapshot[FIELD] = {"destination": _cipher().encrypt(url.encode()).decode(), "due": 0,
                            "attempt": 0, "last": None, "queued_at": int(link.task.created_at.timestamp())}


def _save(link, state):
    if state is None:
        link.snapshot.pop(FIELD, None)
    else:
        link.snapshot[FIELD] = state
    link.save(update_fields=["snapshot"])


@transaction.atomic
def claim_due(limit):
    now = int(time.time())
    messages = []
    rows = (OpenGeneration.objects.select_for_update(skip_locked=True)
            .filter(snapshot__has_key=FIELD, snapshot___seedance_callback__due__lte=now)
            .order_by("snapshot___seedance_callback__due", "created_at")[:limit])
    for link in rows:
        state = link.snapshot[FIELD]
        token = uuid.uuid4().hex
        state.update(lease=token, due=now + LEASE_SECONDS)
        _save(link, state)
        messages.append(("seedance:" + str(link.pk), token))
    return messages


@transaction.atomic
def _begin_attempt(link_id, token, status):
    # Broker redelivery can overlap the first POST. Consume the dispatch token
    # under a lock on the link only, then use a private token for acknowledgement.
    link = OpenGeneration.objects.select_for_update().get(pk=link_id)
    state = link.snapshot.get(FIELD) or {}
    now = int(time.time())
    if state.get("lease") != token or state["due"] <= now:
        return None
    if status in TERMINAL_ATTEMPTS:
        if state["attempt"] >= TERMINAL_ATTEMPTS[status]:
            # The final worker died before acknowledging its request.
            logger.warning("seedance_callback_unconfirmed", extra={"generation_id": str(link.pk)})
            _save(link, None)
            return None
        state["attempt"] += 1
    else:
        # Queued/running notifications get one attempt per observed transition.
        state["last"] = status
    state.pop("preparation_failures", None)
    state.update(lease=uuid.uuid4().hex, due=now + LEASE_SECONDS)
    _save(link, state)
    return state["lease"]


@transaction.atomic
def _finish(link_id, token, status, *, success=False):
    link = OpenGeneration.objects.select_for_update().get(pk=link_id)
    state = link.snapshot.get(FIELD) or {}
    if state.get("lease") != token:
        return
    state.pop("lease")
    delay = 2
    if status is None:
        # A bad master key or missing media signer must not advance "last",
        # consume HTTP attempts or create an unbounded two-second retry loop.
        failures = state.get("preparation_failures", 0)
        if failures >= len(PREPARATION_BACKOFF):
            logger.warning("seedance_callback_preparation_exhausted", extra={"generation_id": str(link.pk)})
            return _save(link, None)
        delay = PREPARATION_BACKOFF[failures]
        state["preparation_failures"] = failures + 1
    elif status == "cancelled":
        return _save(link, None)
    elif status in TERMINAL_ATTEMPTS:
        if success:
            return _save(link, None)
        if state["attempt"] >= TERMINAL_ATTEMPTS[status]:
            logger.warning("seedance_callback_attempts_exhausted", extra={"generation_id": str(link.pk)})
            return _save(link, None)
        delay = 5
    state["due"] = int(time.time()) + delay
    _save(link, state)


def deliver_callback(link_id, token):
    from .open_compat_service import _active_caller
    from ..utils.exception import BusinessException
    link = OpenGeneration.objects.select_related("task", "task__model").get(pk=link_id)
    state = link.snapshot.get(FIELD) or {}
    if not token or state.get("lease") != token or state["due"] <= time.time():
        return
    caller = native.Caller(link.task.user_id, link.application_id, link.key_id)
    try:
        caller = native.access.bind(caller, _active_caller(caller))
        native.access.require_model(caller, link.public_model)
        # Do not allow a caller-controlled Host header to choose the output host.
        server = (os.getenv("HISPEED_PUBLIC_ORIGIN") or "https://hispeed.example.com").rstrip("/")
        body = render(caller, [link], server)[0]
        status = body["status"]
        if state["last"] is None:
            # Even a fast finish must not overwrite the queued event reserved at creation.
            status = "queued"
            body = {k: body[k] for k in ("id", "model", "created_at", "priority", "execution_expires_after",
                    "service_tier", "draft", "quoted_points", "status_url", "safety_identifier", "draft_task_id") if k in body}
            body.update(status=status, updated_at=state["queued_at"], content={}, error=None, usage={},
                        charged_points=0, reconciliation_required=False)
        if status == "cancelled" or status == state["last"]:
            return _finish(link_id, token, status)
        url = _cipher().decrypt(state["destination"].encode()).decode()
        raw = json.dumps(ark_result(body), ensure_ascii=False, separators=(",", ":")).encode()
    except native.OpenError as exc:
        return _finish(link_id, token, "cancelled" if exc.status in (401, 404) else None)
    except BusinessException as exc:
        return _finish(link_id, token, "cancelled" if exc.status_code == 403 else None)
    except InvalidToken:
        return _finish(link_id, token, None)

    attempt = _begin_attempt(link_id, token, status)
    if not attempt or not OpenGeneration.objects.filter(
        pk=link_id, snapshot___seedance_callback__lease=attempt,
        snapshot___seedance_callback__due__gt=int(time.time()),
    ).exists():
        return
    try:
        success = 200 <= transport.post(url, raw, {}, timeout=5) < 300
    except transport.WebhookTransportError:
        success = False
    _finish(link_id, attempt, status, success=success)
