"""Opt-in Django adapter for 40_async. All network operations belong outside these calls.

The caller verifies signed supplier callbacks and upload receipts. Existing webhook
dispatchers still own the delivery lease and its retry schedule. Never run both
the old generation dispatcher and this worker for the same GT.
"""

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction

from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_inference_admission as admission,
)
from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import (
    can_access_admin,
)

from . import catalog, media


class StaleClaim(RuntimeError):
    """The worker must discard its result and must not start another submission."""


@dataclass(frozen=True)
class Claim:
    task_id: int
    request_id: UUID
    token: UUID
    work: str
    attempt_id: int
    submit_key: UUID
    channel_id: int
    upstream_id: str | None


@dataclass(frozen=True)
class Notice:
    channel_id: int
    upstream_id: str
    event_id: str


@transaction.atomic
def enqueue(task_id: int, *, deadline_at: datetime, max_retries: int = 3) -> bool:
    """Call inside acceptance, after creating the GT and the hold."""
    with connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO hs_mm.task_control(task_id,deadline_at,max_retries)
            SELECT t.id,%s,%s FROM hidata_common.generate_tasks t
              JOIN hs_mm.reservations r ON r.task_id=t.id
            WHERE t.id=%s AND t.status='pending' AND r.state='held'
            ON CONFLICT (task_id) DO NOTHING
        """,
            [deadline_at, max_retries, task_id],
        )
        if cur.rowcount:
            return True
        cur.execute("SELECT 1 FROM hs_mm.task_control WHERE task_id=%s", [task_id])
        if cur.fetchone() is None:
            raise ValueError("Expected a pending, funded task")
        return False


@transaction.atomic
def cancel_pending(caller, task_number: str, *, client_ip=None) -> bool:
    """Cancel a funded, unclaimed GT. The caller must already be authenticated."""
    from .billing import release

    with connection.cursor() as cur:
        # Serialize with claim before reading a fresh snapshot of the intent/lease.
        cur.execute(
            """
            SELECT t.id,g.public_model,q.id FROM hidata_common.generate_tasks t
            JOIN hidata_common.open_generations g ON g.task_id=t.id
            JOIN hs_mm.requests q ON q.generation_id=g.id
            WHERE t.task_id=%s AND t.user_id=%s AND q.user_id=t.user_id
              AND g.application_id=%s AND q.application_id=g.application_id
            FOR NO KEY UPDATE OF t
            """,
            [task_number, caller.user_id, caller.app_id],
        )
        row = cur.fetchone()
        if row is None:
            raise PermissionDenied("Task unavailable")
        task_id, model, request_id = row
        catalog.authorize(
            user_id=caller.user_id,
            application_id=caller.app_id,
            key_id=caller.key_id,
            model=model,
            client_ip=client_ip,
            invoke=True,
        )
        cur.execute(
            """
            UPDATE hs_mm.task_control c SET step='done',next_run_at=NULL,last_error='cancelled'
            FROM hidata_common.generate_tasks t JOIN hs_mm.reservations r ON r.task_id=t.id
            WHERE c.task_id=t.id AND t.id=%s AND r.request_id=%s AND r.state='held'
              AND c.step='submit' AND c.lease_token IS NULL AND t.status='pending'
              AND t.provider_task_id IS NULL
              AND coalesce(t.result_summary #>> '{_provider_job,phase}','') NOT IN
                  ('submitting','unknown','accepted','completed')
              AND NOT EXISTS (SELECT FROM hs_mm.attempts a WHERE a.request_id=r.request_id)
            """,
            [task_id, request_id],
        )
        if cur.rowcount != 1:
            return False
        if release(request_id, "cancelled") != "released":
            raise ValueError("Expected a released reservation")
        cur.execute(
            """INSERT INTO hs_mm.audit_events(actor_id,source,event,object_type,object_id)
               VALUES(%s,'api','cancel_pending','request',%s)""",
            [caller.user_id, str(request_id)],
        )
        return True


def _provider_allowed(cur, request_id, route_id):
    # Original admissions count a GT against its release provider. Other writers
    # do not count hs_mm.attempts, so a second counter here would not be atomic.
    quotas = admission._quota_config()
    if not quotas or not quotas.providers:
        return True
    cur.execute(
        """
        SELECT g.snapshot #>> '{release,provider_code}', p.code
        FROM hidata_common.open_generations g
        JOIN hs_mm.requests q ON q.generation_id=g.id
        JOIN hs_mm.routes r ON r.capability_id=q.capability_id
        JOIN hidata_common.ai_providers p ON p.id=r.provider_id
        WHERE q.id=%s AND r.id=%s FOR SHARE OF g,p
    """,
        [request_id, route_id],
    )
    pair = cur.fetchone()
    if not pair or not pair[0]:
        return False
    source, target = pair
    return source == target or not ({source, target} & quotas.providers.keys())


def _publish_review(cur, task_id):
    """Expose a stopped hold via the existing GT status API, once per transition."""
    cur.execute(
        """
        WITH flagged AS (
            UPDATE hidata_common.generate_tasks t
            SET error_code='PROVIDER_RECONCILIATION_REQUIRED',updated_at=clock_timestamp()
            FROM hs_mm.task_control c JOIN hs_mm.reservations r USING(task_id)
            WHERE c.task_id=%s AND t.id=c.task_id AND c.step='review' AND r.state='held'
              AND t.status IN ('pending','processing')
              AND t.error_code IS DISTINCT FROM 'PROVIDER_RECONCILIATION_REQUIRED'
            RETURNING r.request_id,c.last_error
        )
        INSERT INTO hs_mm.audit_events(source,event,object_type,object_id,error_code)
        SELECT 'worker','reconciliation_required','request',request_id::text,last_error FROM flagged
        """,
        [task_id],
    )


@transaction.atomic(durable=True)
def claim(task_id: int, route_id: int | None = None, ttl_seconds: int = 60) -> Claim | None:
    """Return an execution right only after commit. Only work=submit permits a new POST."""
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT r.request_id,q.capability_id,c.step,r.state,t.status
            FROM hidata_common.generate_tasks t
            JOIN hs_mm.reservations r ON r.task_id=t.id
            JOIN hs_mm.requests q ON q.id=r.request_id
            JOIN hs_mm.task_control c ON c.task_id=t.id
            WHERE t.id=%s AND (c.next_run_at<=clock_timestamp() OR c.lease_until<=clock_timestamp())
            FOR NO KEY UPDATE OF t SKIP LOCKED
        """,
            [task_id],
        )
        row = cur.fetchone()
        if row is None:
            return None
        request_id, capability_id, step, funding, status = row
        if step == "submit" and funding == "held" and status in {"pending", "processing"}:
            cur.execute(
                "SELECT route_id FROM hs_mm.attempts WHERE request_id=%s AND state='rejected'", [request_id]
            )
            excluded = [r[0] for r in cur.fetchall()]
            if route_id is None:
                cur.execute("SELECT hs_mm.pick_route(%s, %s::bigint[])", [capability_id, excluded])
                route_id = cur.fetchone()[0]
            elif route_id in excluded:
                raise ValueError("Route already rejected this task")
            issue = None
            if route_id is None:
                issue = "no_route"
            elif not _provider_allowed(cur, request_id, route_id):
                issue = "provider_quota"
            elif not media._inputs_ready(request_id):
                issue = "input_unavailable"
            if issue:
                # No safe submission. Retain the hold for explicit review.
                cur.execute(
                    """
                    UPDATE hs_mm.task_control SET step='review',next_run_at=NULL,last_error=%s
                    WHERE task_id=%s AND step='submit' AND lease_token IS NULL
                """,
                    [issue, task_id],
                )
                _publish_review(cur, task_id)
                return None
        cur.execute("SELECT * FROM hs_mm.claim_task(%s,%s,%s)", [task_id, route_id, ttl_seconds])
        row = cur.fetchone()
        if row is None:
            # The SQL function can stop an expired or repeatedly lost lease
            # without returning a new ticket. Only an actual review is flagged.
            _publish_review(cur, task_id)
            return None
        work, token, attempt_id, submit_key = row
        if attempt_id is None:
            # A legacy provider job is visible but has no safe attempt binding.
            cur.execute("SELECT hs_mm.finish_task_step(%s,%s,'review',0,'unbound_attempt')", [task_id, token])
            _publish_review(cur, task_id)
            return None
        cur.execute(
            """
            UPDATE hidata_common.generate_tasks SET status='processing',
                started_at=coalesce(started_at,clock_timestamp()),updated_at=clock_timestamp()
            WHERE id=%s AND status='pending'
        """,
            [task_id],
        )
        cur.execute("SELECT channel_id,upstream_id FROM hs_mm.attempts WHERE id=%s", [attempt_id])
        channel_id, upstream_id = cur.fetchone()
        return Claim(task_id, request_id, token, work, attempt_id, submit_key, channel_id, upstream_id)


def _lock(cur, claim: Claim) -> str:
    # The wallet locks GT first too. Validate the persisted lease again at finish.
    cur.execute("SELECT hs_mm.lock_task(%s)", [claim.request_id])
    cur.execute(
        """
        SELECT a.state FROM hs_mm.task_control c
        JOIN hs_mm.reservations r ON r.task_id=c.task_id
        JOIN hs_mm.attempts a ON a.request_id=r.request_id
        WHERE c.task_id=%s AND c.lease_token=%s AND c.lease_until>clock_timestamp()
          AND r.request_id=%s AND r.state='held' AND a.id=%s AND a.channel_id=%s
          AND a.submit_key=%s AND a.upstream_id IS NOT DISTINCT FROM %s
          AND c.step=%s AND a.state<>'rejected'
        FOR UPDATE OF c,a
    """,
        [
            claim.task_id,
            claim.token,
            claim.request_id,
            claim.attempt_id,
            claim.channel_id,
            claim.submit_key,
            claim.upstream_id,
            "reconcile" if claim.work == "submit" else claim.work,
        ],
    )
    row = cur.fetchone()
    if row is None:
        raise StaleClaim("Lease or supplier attempt no longer current")
    return row[0]


def _finish(cur, claim, step, delay=0, error=None):
    cur.execute(
        "SELECT hs_mm.finish_task_step(%s,%s,%s,%s,%s)", [claim.task_id, claim.token, step, delay, error]
    )
    if step == "review" or (error and step != "done"):
        # Exhausted retries can turn a requested poll/store into review.
        _publish_review(cur, claim.task_id)


@transaction.atomic
def pause_for_review(claim: Claim, reason: str):
    """Stop automatic recovery, retaining the hold and the original attempt."""
    with connection.cursor() as cur:
        _lock(cur, claim)
        _finish(cur, claim, "review", error=reason)


@transaction.atomic
def release_unsubmitted(task_id: int, *, actor_id: int, release):
    """Explicit admin decision for blocked routes or inputs, never an automatic timeout refund."""
    actor = User.objects.filter(pk=actor_id).only("account", "status", "role").first()
    if not can_access_admin(actor):
        raise PermissionDenied("Administrator required")
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT t.id FROM hidata_common.generate_tasks t WHERE t.id=%s
              AND t.status IN ('pending','processing') AND t.provider_task_id IS NULL
              AND coalesce(t.result_summary #>> '{_provider_job,phase}','') NOT IN
                  ('submitting','unknown','accepted','completed')
            FOR NO KEY UPDATE
        """,
            [task_id],
        )
        if not cur.fetchone():
            raise ValueError("GT not available for review")
        cur.execute(
            """
            SELECT r.request_id,c.last_error FROM hs_mm.reservations r
            JOIN hs_mm.task_control c USING(task_id)
            WHERE r.task_id=%s AND r.state='held' AND c.step='review'
              AND c.last_error IN ('provider_quota','input_unavailable','no_route','deadline')
              AND NOT EXISTS (SELECT FROM hs_mm.attempts a
                              WHERE a.request_id=r.request_id AND a.state<>'rejected')
            FOR UPDATE OF c
        """,
            [task_id],
        )
        row = cur.fetchone()
        if row is None:
            raise ValueError("Cannot prove that all submissions were rejected")
        request_id, reason = row
        if release(request_id, reason) != "released":
            raise ValueError("Expected a released reservation")
        cur.execute("UPDATE hs_mm.task_control SET step='done' WHERE task_id=%s", [task_id])
        cur.execute(
            """
            INSERT INTO hs_mm.audit_events(actor_id,source,event,object_type,object_id,error_code)
            VALUES(%s,'worker','release_unsubmitted','request',%s,%s)
        """,
            [actor_id, str(request_id), reason],
        )


def _serialize_job(cur, channel_id, upstream_id):
    # An inbox event may arrive before any attempt has this identifier.
    # Use one transaction lock per job even when there is no row to lock yet.
    cur.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
        [f"hs_mm.callback:{channel_id}:{upstream_id}"],
    )


def _conflicting_terminal(cur, channel_id, upstream_id, state):
    cur.execute(
        """
        SELECT 1 FROM hs_mm.callback_inbox
        WHERE channel_id=%s AND upstream_id=%s AND state IN ('pending','review','applied')
          AND event_type<>'progress'
          AND (event_type='succeeded')<>%s
        LIMIT 1
        """,
        [channel_id, upstream_id, state == "succeeded"],
    )
    return cur.fetchone() is not None


def _retire_pending(cur, channel_id, upstream_id):
    # A poll may win against a pending callback. Close redundant events in
    # the same transaction, including progress that arrived before the job ID.
    cur.execute(
        """
        UPDATE hs_mm.callback_inbox i SET attempt_id=a.id,processed_at=clock_timestamp(),
            state=CASE WHEN i.event_type='progress' OR i.event_type=a.state
                         OR (i.event_type='cancelled' AND a.state='failed')
                       THEN 'ignored' ELSE 'review' END
        FROM hs_mm.attempts a
        WHERE i.channel_id=%s AND i.upstream_id=%s AND i.state='pending'
          AND a.channel_id=i.channel_id AND a.upstream_id=i.upstream_id
          AND a.state IN ('failed','succeeded')
        """,
        [channel_id, upstream_id],
    )
    return cur.rowcount


@transaction.atomic
def receive_callback(notice: Notice, *, event_type: str, verified_body: bytes) -> bool:
    """Persist the digest of a verified, canonical receipt, even before submit returns."""
    if not isinstance(verified_body, bytes) or not verified_body:
        raise ValueError("Missing verified callback payload")
    digest = sha256(verified_body).digest()
    key = [notice.channel_id, notice.upstream_id, notice.event_id]
    with connection.cursor() as cur:
        _serialize_job(cur, notice.channel_id, notice.upstream_id)
        cur.execute(
            """
            INSERT INTO hs_mm.callback_inbox(channel_id,upstream_id,event_id,event_type,body_digest)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT(channel_id,upstream_id,event_id) DO NOTHING
        """,
            [*key, event_type, digest],
        )
        if cur.rowcount:
            # Late receipts cannot revive terminal GTs. Conflicting terminal evidence needs review.
            return not _retire_pending(cur, notice.channel_id, notice.upstream_id)
        cur.execute(
            """
            SELECT event_type,body_digest FROM hs_mm.callback_inbox
            WHERE channel_id=%s AND upstream_id=%s AND event_id=%s
        """,
            key,
        )
        saved_type, saved_digest = cur.fetchone()
        if (saved_type, bytes(saved_digest)) != (event_type, digest):
            raise ValueError("Conflicting callback payload")
        return False


def _consume(cur, attempt_id, notice, state):
    cur.execute(
        """
        UPDATE hs_mm.callback_inbox SET state='applied',attempt_id=%s,processed_at=clock_timestamp()
        WHERE channel_id=%s AND upstream_id=%s AND event_id=%s AND state='pending'
          AND CASE event_type WHEN 'progress' THEN 'accepted' WHEN 'cancelled' THEN 'failed'
                  ELSE event_type END=%s
    """,
        [attempt_id, notice.channel_id, notice.upstream_id, notice.event_id, state],
    )
    if cur.rowcount != 1:
        raise ValueError("Missing, conflicting or already applied receipt")


@transaction.atomic
def record_outcome(
    claim: Claim,
    *,
    state: str,
    upstream_id=None,
    error=None,
    retry_after=0,
    http_status=None,
    notice: Notice | None = None,
    release=None,
):
    """Write a confirmed result or an uncertain submission. Timeouts never release funds."""
    with connection.cursor() as cur:
        old = _lock(cur, claim)
        if state not in {"rejected", "accepted", "succeeded", "unknown", "failed"} or old == "succeeded":
            raise ValueError("Invalid upstream outcome")
        if upstream_id is not None and claim.upstream_id not in (None, upstream_id):
            raise ValueError("Supplier job changed")
        upstream_id = claim.upstream_id if upstream_id is None else upstream_id
        if state == "failed" and not upstream_id:
            raise ValueError("Expected an identified failed job, otherwise reconcile")
        if notice is not None and (notice.channel_id, notice.upstream_id) != (
            claim.channel_id,
            upstream_id,
        ):
            raise ValueError("Callback does not belong to the selected job")
        if state == "unknown" and old == "accepted":
            # A failed poll does not revoke the original acknowledgement.
            _finish(cur, claim, "poll", retry_after, error or "poll_timeout")
            return
        terminal = state in {"failed", "succeeded"} and upstream_id is not None
        if terminal:
            _serialize_job(cur, claim.channel_id, upstream_id)
            if _conflicting_terminal(cur, claim.channel_id, upstream_id, state):
                _finish(cur, claim, "review", error="conflicting_outcome")
                return
        if state != old:
            cur.execute(
                """
                UPDATE hs_mm.attempts SET state=%s,upstream_id=%s,http_status=%s,error_code=%s,
                  finished_at=CASE WHEN %s IN ('rejected','failed','succeeded') THEN clock_timestamp() END
                WHERE id=%s
            """,
                [state, upstream_id, http_status, error, state, claim.attempt_id],
            )
            if upstream_id:
                cur.execute(
                    """
                    UPDATE hidata_common.generate_tasks SET provider_task_id=%s,updated_at=clock_timestamp()
                    WHERE id=%s AND (provider_task_id IS NULL OR provider_task_id=%s)
                """,
                    [upstream_id, claim.task_id, upstream_id],
                )
                if cur.rowcount != 1:
                    raise ValueError("GT bound to a different supplier job")
        if notice is not None:
            _consume(cur, claim.attempt_id, notice, state)
        if terminal:
            _retire_pending(cur, claim.channel_id, upstream_id)
        if state == "failed":
            if release is None or not error:
                raise ValueError("Confirmed failure requires a release handler and reason")
            release(claim.request_id, error)
            _finish(cur, claim, "done", error=error)
        elif state == "unknown":
            _finish(cur, claim, "reconcile", retry_after, error or "submit_timeout")
        elif state == "rejected":
            _finish(cur, claim, "submit", retry_after, error)
        else:
            _finish(cur, claim, "poll" if state == "accepted" else "store", retry_after)


@transaction.atomic
def resolve_review_failure(task_id: int, *, actor_id: int, notice: Notice) -> bool:
    """Resolve an expired accepted job from an authenticated failure receipt.

    Internal only. The operator is authenticated by the server. The receipt must
    already exist in the verified inbox; neither a supplied status nor a timeout
    can be used as evidence. No new supplier request or lease is created.
    """
    from .billing import release

    actor = User.objects.filter(pk=actor_id).only("account", "status", "role").first()
    if not can_access_admin(actor):
        raise PermissionDenied("Administrator required")
    with connection.cursor() as cur:
        cur.execute(
            "SELECT id FROM hidata_common.generate_tasks WHERE id=%s FOR NO KEY UPDATE",
            [task_id],
        )
        if not cur.fetchone():
            raise ValueError("Unknown task")
        _serialize_job(cur, notice.channel_id, notice.upstream_id)
        cur.execute(
            """
            SELECT r.request_id,a.id,a.state,r.state,t.status,c.step,c.last_error,i.state,i.attempt_id
            FROM hidata_common.generate_tasks t
            JOIN hs_mm.task_control c ON c.task_id=t.id
            JOIN hs_mm.reservations r ON r.task_id=t.id AND r.user_id=t.user_id
            JOIN hs_mm.attempts a ON a.request_id=r.request_id AND a.upstream_id=t.provider_task_id
            JOIN hs_mm.callback_inbox i ON i.channel_id=a.channel_id AND i.upstream_id=a.upstream_id
            WHERE t.id=%s AND t.cost_point=0 AND c.lease_token IS NULL
              AND i.channel_id=%s AND i.upstream_id=%s AND i.event_id=%s AND i.event_type='failed'
            FOR UPDATE OF c,r,a,i
            """,
            [task_id, notice.channel_id, notice.upstream_id, notice.event_id],
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("No verified failure for this job")
        request_id, attempt_id, attempt, funds, status, step, reason, event, bound = row
        current = (attempt, funds, status, step, event)
        if current == ("failed", "released", "failed", "done", "applied") and bound == attempt_id:
            return False
        if (
            current != ("accepted", "held", "processing", "review", "pending")
            or reason in {"conflicting_outcome", "conflicting_progress"}
            or _conflicting_terminal(cur, notice.channel_id, notice.upstream_id, "failed")
        ):
            raise ValueError("Expected a reviewed, accepted job with unambiguous evidence")
        cur.execute(
            """
            UPDATE hs_mm.attempts SET state='failed',finished_at=clock_timestamp(),error_code='upstream_failed'
            WHERE id=%s AND state='accepted'
            """,
            [attempt_id],
        )
        _consume(cur, attempt_id, notice, "failed")
        _retire_pending(cur, notice.channel_id, notice.upstream_id)
        if release(request_id, "upstream_failed") != "released":
            raise ValueError("Expected a released reservation")
        cur.execute(
            "UPDATE hs_mm.task_control SET step='done',last_error='upstream_failed' WHERE task_id=%s",
            [task_id],
        )
        cur.execute(
            """
            INSERT INTO hs_mm.audit_events(actor_id,source,event,object_type,object_id,channel_id)
            VALUES(%s,'admin','resolve_review_failure','request',%s,%s)
            """,
            [actor_id, str(request_id), notice.channel_id],
        )
        return True


@transaction.atomic(durable=True)
def prepare_output(claim: Claim, *, role: str, mime: str, size: int) -> media.StagedFile:
    """Reserve a private object key before uploading. The staged file is invisible."""
    with connection.cursor() as cur:
        if _lock(cur, claim) != "succeeded" or claim.work != "store":
            raise ValueError("Not ready to store media")
        return media._stage(claim, role, mime, size)


@transaction.atomic
def deliver(claim: Claim, *, outputs, settle):
    """Only verified, persisted objects may enter this transaction. No upload inside it."""
    with connection.cursor() as cur:
        if _lock(cur, claim) != "succeeded" or claim.work != "store":
            raise ValueError("Not ready to publish results")
        receipt = settle(claim.request_id)
        media._publish(claim, outputs)
        _finish(cur, claim, "done")
        return receipt


@transaction.atomic(durable=True)
def begin_delivery(
    *,
    token: UUID,
    event_type: str,
    attempt_no: int,
    delivery_id: UUID | None = None,
    generation_id: UUID | None = None,
) -> bool:
    """After acquiring a legacy webhook lease, POST only if this marker is new."""
    with connection.cursor() as cur:
        cur.execute(
            """
            INSERT INTO hs_mm.delivery_attempts(lease_token,delivery_id,generation_id,event_type,attempt_no)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING
        """,
            [token, delivery_id, generation_id, event_type, attempt_no],
        )
        return bool(cur.rowcount)


@transaction.atomic
def finish_delivery(token: UUID, *, http_status: int | None = None, error: str | None = None) -> bool:
    """Only record the result of this lease. Legacy acknowledgement still needs its CAS."""
    with connection.cursor() as cur:
        cur.execute(
            """
            UPDATE hs_mm.delivery_attempts SET finished_at=clock_timestamp(),http_status=%s,error_code=%s
            WHERE lease_token=%s AND finished_at IS NULL
        """,
            [http_status, error, token],
        )
        if cur.rowcount:
            return True
        cur.execute(
            "SELECT http_status,error_code FROM hs_mm.delivery_attempts WHERE lease_token=%s", [token]
        )
        if cur.fetchone() != (http_status, error):
            raise ValueError("Unknown delivery or conflicting acknowledgement")
        return False
