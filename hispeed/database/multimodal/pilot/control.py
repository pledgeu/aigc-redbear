"""Opt-in canary operations. No route is registered on import.

Use after authenticating the caller. A grant and all quote facts are supplied by
the service, never parsed from the user's payload. No fallback after selection.
"""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from uuid import UUID

from django.core.exceptions import PermissionDenied
from django.db import connection, transaction
from django.utils.timezone import now

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import BillingMapper
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import GenerationMapper
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import can_access_admin

from ..gateway import billing, worker


@dataclass(frozen=True)
class Grant:
    user_id: int
    app_id: UUID
    key_id: UUID
    model: str
    version: int
    operation: str
    profile: str
    limit: int


@transaction.atomic
def admit(grant, *, caller, body, token, cost_bound: Decimal, bounds, client_ip):
    """Admit one bounded, no-input-file image or audio task in the isolated pilot."""
    if (
        not isinstance(grant, Grant)
        or not caller.key_id
        or (caller.user_id, caller.app_id, caller.key_id, body.model)
        != (grant.user_id, grant.app_id, grant.key_id, grant.model)
        or body.input_files
        or type(body.max_points) is not int
        or not 0 < body.max_points <= grant.limit
        or not isinstance(cost_bound, Decimal)
        or not cost_bound.is_finite()
        or cost_bound <= 0
    ):
        raise PermissionDenied("Outside pilot scope")
    if not hasattr(GenerationMapper, "LEGACY"):
        raise RuntimeError("Legacy execution fence missing")
    with connection.cursor() as cur:
        cur.execute(
            "SELECT current_database(),current_user,current_setting('listen_addresses'),inet_client_addr()"
        )
        if cur.fetchone() != ("hsmm_pilot", "trial_pilot", "", None):
            raise RuntimeError("Requires the isolated pilot cluster")
    accepted = billing.submit(
        caller=caller,
        body=body,
        idempotency_key=token,
        client_ip=client_ip,
        operation=grant.operation,
        profile=grant.profile,
        cost_bound_cny=cost_bound,
        bounds=bounds,
        enqueue=lambda pk: worker.enqueue(pk, deadline_at=now() + timedelta(minutes=30)),
    )
    # The idempotency index is shared with the original endpoint. Never assume
    # a replay belongs to this writer, even when its price and payload match.
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT 1 FROM hs_mm.requests q JOIN hs_mm.capabilities c ON q.capability_id=c.id
            JOIN hs_mm.reservations r ON r.request_id=q.id JOIN hs_mm.task_control w USING(task_id)
            JOIN hidata_common.generate_tasks t ON t.id=r.task_id
            WHERE q.id=%s AND r.task_id=%s AND q.application_id=%s AND q.key_id=%s AND q.user_id=%s
              AND c.version=%s AND c.operation=%s AND c.profile=%s AND c.family IN ('image','audio')
              AND t.pricing_snapshot ? 'hs_mm' AND t.quoted_point BETWEEN 1 AND %s
        """,
            [
                accepted.request_id,
                accepted.task_id,
                grant.app_id,
                grant.key_id,
                grant.user_id,
                grant.version,
                grant.operation,
                grant.profile,
                body.max_points,
            ],
        )
        if not cur.fetchone():
            raise PermissionDenied("Another writer, version or key owns this request")
    return accepted


@transaction.atomic
def reverse_undeliverable(request_id, *, actor_id):
    """Confirmed private-object loss after capture, before notification or reuse.

    The caller separately checks the object store. This does not delete objects.
    Published notifications, text outputs and downstream reuse require manual
    compensation. Only run in the isolated pilot.
    """
    actor = User.objects.filter(pk=actor_id).only("account", "status", "role").first()
    if not can_access_admin(actor):
        raise PermissionDenied("Administrator required")
    with connection.cursor() as cur:
        cur.execute(
            "SELECT current_database(),current_user,current_setting('listen_addresses'),inet_client_addr()"
        )
        if cur.fetchone() != ("hsmm_pilot", "trial_pilot", "", None):
            raise RuntimeError("Requires the isolated pilot cluster")
        cur.execute("SELECT hs_mm.lock_task(%s)", [request_id])
        cur.execute(
            """
            SELECT r.state,r.task_id,r.charged_points,t.error_code,t.user_id,t.finished_at FROM hs_mm.reservations r
            JOIN hs_mm.task_control w USING(task_id) JOIN hidata_common.generate_tasks t ON t.id=r.task_id
            WHERE r.request_id=%s AND w.step='done' AND t.pricing_snapshot ? 'hs_mm'
            FOR UPDATE OF r,w
        """,
            [request_id],
        )
        row = cur.fetchone()
        if not row:
            raise ValueError("Unfinished request")
        state, task_id, paid, error, owner, captured_at = row
        if state == "refunded" and error == "DELIVERY_REVERSED":
            return False
        if state != "captured" or paid <= 0:
            raise ValueError("No net charge to reverse")
        if captured_at is None:
            raise ValueError("Missing capture time")
        cur.execute(
            """
            SELECT g.id FROM hidata_common.open_generations g WHERE g.id=%s AND g.task_id=%s
              AND NOT (g.snapshot ? '_seedance_callback')
              AND NOT EXISTS (SELECT FROM hidata_common.open_webhook_deliveries d WHERE d.generation_id=g.id)
              AND NOT EXISTS (SELECT FROM hs_mm.delivery_attempts d WHERE d.generation_id=g.id)
            FOR UPDATE OF g
        """,
            [request_id, task_id],
        )
        if not cur.fetchone():
            raise ValueError("Requires notification reconciliation")
        cur.execute(
            """
            SELECT file_id FROM hidata_common.generate_task_outputs WHERE generation_task_pk=%s
            ORDER BY file_id FOR SHARE
        """,
            [task_id],
        )
        files = [r[0] for r in cur]
        if not files or None in files or len(files) != len(set(files)):
            raise ValueError("Expected distinct private media")
        cur.execute(
            """
            UPDATE hs_mm.file_policies SET state='quarantined'
            WHERE file_id=ANY(%s) AND origin_generation_id=%s AND state='ready'
        """,
            [files, request_id],
        )
        if cur.rowcount != len(files):
            raise ValueError("Missing owned file policy")
        cur.execute(
            """
            SELECT 1 FROM hs_mm.request_files WHERE file_id=ANY(%s)
              AND (request_id<>%s OR direction<>'out')
        """,
            [files, request_id],
        )
        if cur.fetchone():
            raise ValueError("Result already referenced")
        cur.execute("UPDATE hidata_common.files SET status=0 WHERE id=ANY(%s) AND status=1", [files])
        if cur.rowcount != len(files):
            raise ValueError("File unavailable")
        # Both older link snapshots and task inputs can already reference the
        # result. A production cutover also needs a common lock at legacy admission.
        cur.execute(
            """
            SELECT 1 FROM hidata_common.generate_tasks t
            LEFT JOIN hidata_common.open_generations g ON g.task_id=t.id
            CROSS JOIN unnest(%s::bigint[]) id_list(file_id)
            WHERE t.user_id=%s AND (
                t.input_files @> jsonb_build_array(jsonb_build_object('file_id',id_list.file_id))
                OR g.snapshot->'input_files' @> jsonb_build_array(jsonb_build_object('file_id',id_list.file_id)))
            LIMIT 1
        """,
            [files, owner],
        )
        if cur.fetchone():
            raise ValueError("Legacy task references this file")
        cur.execute(
            "SELECT state FROM hs_mm.apply_wallet(%s,'refund',NULL,'delivery_reversed')", [request_id]
        )
        if cur.fetchone() != ("refunded",):
            raise ValueError("Reversal did not settle")
        # Report procurement on the original capture date, refund on ledger time.
        cur.execute(
            "UPDATE hidata_common.generate_tasks SET finished_at=%s WHERE id=%s", [captured_at, task_id]
        )
        if BillingMapper.get_point_account_for_update(owner) is None:
            raise ValueError("Wallet sync failed")
        cur.execute(
            """
            INSERT INTO hs_mm.audit_events(actor_id,source,event,object_type,object_id,changes)
            VALUES (%s,'admin','delivery_reversed','request',%s,jsonb_build_object('points',%s::bigint))
        """,
            [actor_id, str(request_id), paid],
        )
    return True
