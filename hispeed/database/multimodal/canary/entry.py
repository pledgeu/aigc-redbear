"""Only for one server-enrolled identity. No replay or rejected submission can fall back to the old writer."""

import json
import logging
import os
from contextlib import contextmanager
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

from django.db import DatabaseError, connections, connection
from django.utils.timezone import now
from applications.hidata_backend.hidata_common_backend.src.service import open_platform_service as legacy
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import OpenError

from ..gateway import billing, worker
from . import provider

ROOT = Path("/run/hsmm")
LOG = logging.getLogger(__name__)


def _check(ok):
    if not ok:
        raise OpenError(403, "trial_denied", "不在本次内部试用范围")


def enrollment():
    config = json.loads((ROOT / "approved.json").read_text())
    _check(str(config["user"]) == os.environ["HISPEED_MM_ACCOUNT"] and config["user"] > 0)
    return config


@contextmanager
def pilot():
    """Install a private thread-local connection for this synchronous operation only."""
    previous = connections["default"]
    if previous.in_atomic_block or previous.vendor != "postgresql":
        raise RuntimeError("Requires a separate top-level transaction")
    private = previous.copy(alias="default")
    private.settings_dict.update(
        USER="hs_login_pilot",
        PASSWORD=(ROOT / "pilot").read_text().strip(),
        CONN_MAX_AGE=0,
        OPTIONS={
            "options": "-c search_path=pg_catalog,hs_mm_access,hidata_common,pg_temp "
            "-c lock_timeout=3000 -c statement_timeout=15000",
            "connect_timeout": 3,
        },
    )
    connections["default"] = private
    try:
        with connection.cursor() as cur:
            cur.execute(
                """SELECT current_user,session_user,current_database(),rolsuper FROM pg_roles WHERE rolname=current_user"""
            )
            role, login, db, elevated = cur.fetchone()
            _check(role == login == "hs_login_pilot" and db in {"hispeed", "hsmm_canary"} and not elevated)
        yield
    finally:
        connections["default"] = previous
        private.close()


def authorize(caller, body, token):
    cfg = enrollment()
    _check(
        caller.user_id == cfg["user"]
        and str(caller.app_id) == cfg["app"]
        and str(caller.key_id) == cfg["key"]
    )
    _check(isinstance(token, str) and 8 <= len(token) <= 128 and not body.input_files)
    spec = cfg["slots"].get(sha256(token.encode()).hexdigest())
    _check(spec and spec["slot"] in {"fault", "audio", "image"})
    payload = body.model_dump(exclude={"input_files"})
    _check(spec["digest"] == billing._digest(payload))
    image = spec["slot"] == "image"
    _check(
        body.model == ("doubao-seedream-5-5" if image else "doubao-tts-2.0")
        and body.max_points == (44 if image else 2)
    )
    return spec["slot"]


def _slot(caller, slot):
    with connection.cursor() as cur:
        cur.execute(
            """SELECT s.capability_id,s.connection_id,s.limit_points FROM hs_mm.canary_slots s
              WHERE s.slot=%s AND s.user_id=%s AND s.application_id=%s AND s.key_id=%s
                AND s.enabled AND s.expires_at>clock_timestamp()""",
            [slot, caller.user_id, caller.app_id, caller.key_id],
        )
        row = cur.fetchone()
        _check(row)
        return row


def _create(caller, body, token):
    slot = authorize(caller, body, token)
    caller = legacy.access.bind(caller)
    legacy.access.require_write(caller)
    prior = (
        legacy.OpenGeneration.objects.select_related("task")
        .filter(application_id=caller.app_id, idempotency_digest=legacy._digest(token))
        .first()
    )
    if prior:
        _check(
            prior.key_id == caller.key_id
            and prior.snapshot.get("hs_mm")
            and prior.request_hash == billing._digest(body.model_dump(exclude={"input_files"}))
        )
        return legacy.reads.one(prior, caller)
    with pilot():
        cap, conn, limit = _slot(caller, slot)
    quote = provider.quote(caller, body)
    _check(quote.connection_id == str(conn) and 0 < quote.quoted_points <= limit == body.max_points)
    with pilot():
        accepted = billing.submit(
            caller=caller,
            body=body,
            idempotency_key=token,
            operation=quote.operation,
            profile="internal_fault_v1" if slot == "fault" else "internal_live_v1",
            provider_quote=quote,
            cost_bound_cny=quote.cost_bound_cny,
            bounds=(billing.Item("in", "prompt", "text"), billing.Item("out", "result", quote.family)),
            enqueue=lambda pk: worker.enqueue(pk, deadline_at=now() + timedelta(minutes=30), max_retries=5),
        )
    link = legacy.OpenGeneration.objects.select_related("task").get(pk=accepted.request_id)
    _check(link.key_id == caller.key_id and link.snapshot["hs_mm"]["capability"] == cap)
    return legacy.reads.one(link, caller)


def create(caller, body, token, *, request_fingerprint, require_chat):
    _check(request_fingerprint is None and not require_chat)
    try:
        return _create(caller, body, token)
    except OpenError:
        raise
    except Exception as exc:
        # Only map the exact hold failures from 30_wallet.sql at admission.
        # Unrelated P0001s and infrastructure errors must stay unavailable.
        cause = exc.__cause__
        if isinstance(exc, DatabaseError) and getattr(cause, "sqlstate", None) == "P0001":
            reason = getattr(getattr(cause, "diag", None), "message_primary", None)
            if reason == "insufficient available or frozen points":
                raise OpenError(402, "insufficient_points", "积分余额不足") from None
            if reason == "key_spend_limit_exceeded":
                raise OpenError(402, "key_spend_limit_exceeded", "此 API Key 的可用消费额度不足") from None
        # Never log prompts, connection data, SQL values, credentials, result URLs or upstream bodies.
        LOG.error(
            "internal admission type=%s sqlstate=%s",
            type(exc).__name__,
            getattr(exc.__cause__, "sqlstate", None),
        )
        raise OpenError(503, "trial_unavailable", "内部试用受理异常，请按原请求查询") from None
