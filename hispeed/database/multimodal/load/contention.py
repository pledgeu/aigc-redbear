"""Race different paid requests against the last available funds in the disposable lab."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.db import DatabaseError, connection, connections, transaction

from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApiKey,
    OpenApiKeyBudget,
    OpenApplication,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_billing_audit import (
    GenerationBillingAuditService,
)
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import OpenError
from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import Caller, keys

from ..gateway import worker
from ..tests import world
from .clients import create_accounts, enqueue, login, stage_success

WIDTH = 4


@transaction.atomic
def _accounts(count, wave, family):
    # One quote costs 13 points. Exactly one contender can reserve the 25 points
    # available either in a shared wallet or within a CNY 0.25 key budget.
    owners = create_accounts(
        count,
        prefix=f"burst-{wave}-{int(family)}",
        credit=1000 if family else 25,
        limit=Decimal("0.25") if family else Decimal("10"),
    )
    groups = []
    for owner in owners:
        group = [owner]
        app = OpenApplication.objects.get(pk=owner.app_id)
        budget = OpenApiKey.objects.get(pk=owner.key_id).budget
        for i in range(1, WIDTH):
            if not family:
                app = OpenApplication.objects.create(owner_id=owner.user_id, name=f"other-{i}")
                budget = OpenApiKeyBudget.objects.create(application=app, spend_limit_cny=10)
            key = OpenApiKey.objects.create(
                application=app,
                budget=budget,
                name=f"burst-{i}",
                prefix="lab",
                digest=uuid4().hex + uuid4().hex,
            )
            group.append(Caller(owner.user_id, app.pk, key.pk))
        groups.append(group)
    return groups


def _concurrent(inputs, fn):
    """Only start once all clients have an authenticated private socket."""
    gate = Barrier(len(inputs), timeout=30)

    def invoke(value):
        try:
            login()
            gate.wait()
            return fn(value)
        except Exception:
            gate.abort()
            raise
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(inputs)) as pool:
        return list(pool.map(invoke, inputs))


def _compete(inputs, fn):
    replies = _concurrent([entry for entry in inputs for _ in range(WIDTH)], fn)
    return [replies[i : i + WIDTH] for i in range(0, len(replies), WIDTH)]


def _submit(request):
    caller, key = request
    return world.submit(key, caller=caller, enqueue=enqueue)


def _limited(request, family):
    try:
        return _submit(request)
    except OpenError as exc:
        if not family or (exc.status, exc.code) != (402, "key_spend_limit_exceeded"):
            raise
    except DatabaseError as exc:
        error = exc.__cause__
        if (
            family
            or error.sqlstate != "P0001"
            or error.diag.message_primary != "insufficient available or frozen points"
        ):
            raise
    return None


def _timeout(ticket):
    job = f"slow-{ticket.task_id}"
    send = worker.claim(ticket.task_id)
    assert send.work == "submit"
    worker.record_outcome(send, state="accepted", upstream_id=job)
    poll = worker.claim(ticket.task_id)
    assert poll.work == "poll" and poll.upstream_id == job
    worker.record_outcome(poll, state="unknown", error="poll_timeout")
    retry = worker.claim(ticket.task_id)
    assert retry.work == "poll" and retry.upstream_id == job and retry.attempt_id == send.attempt_id
    return retry


def _fail(claim):
    try:
        worker.record_outcome(claim, state="failed", error="upstream_failed", release=world.release)
        applied = True
    except worker.StaleClaim:
        applied = False
    assert world.release(claim.request_id, "upstream_failed") == "released"
    return applied


def _deliver(prepared):
    claim, obj, settle = prepared
    try:
        assert worker.deliver(claim, outputs=[obj], settle=settle) == 7
        applied = True
    except worker.StaleClaim:
        applied = False
    assert settle(claim.request_id) == 7
    return applied


def _audit(groups, *, family, refunded=False, captured=False):
    held = 0 if refunded else 13
    charged = 7 if captured else 0
    credit = 1000 if family else 25
    for group in groups:
        uid = group[0].user_id
        report = GenerationBillingAuditService.audit_user(uid)
        assert not report["issues"], report["issues"]
        assert report["checked_task_count"] == 1 + captured
        assert report["checked_transaction_count"] == 1 + refunded + 2 * captured
        assert report["balance"] == credit - held - charged and report["frozen_balance"] == held
        # Rejects must leave neither an unbound generation link nor a second budget hold.
        rows = [r for app in (group[:1] if family else group) for r in keys(app)["items"]]
        assert len(rows) == WIDTH and sum(r["request_count"] for r in rows) == 1 + captured
        assert sum(r["charged_points"] for r in rows) == charged
        factor = WIDTH if family else 1  # Each key exposes the same family total.
        for field, points in (("reserved_cny", held), ("spent_cny", charged)):
            assert sum(Decimal(r[field]) for r in rows) == Decimal(points * factor) / 100
        with connection.cursor() as cur:
            cur.execute(
                """
                SELECT count(*),count(*) FILTER(WHERE g.task_id IS NULL),
                       count(q.id),count(r.request_id),count(c.task_id),count(a.id),
                       count(o.id),count(b.attempt_id)
                FROM open_generations g JOIN open_applications app ON app.id=g.application_id
                LEFT JOIN hs_mm.requests q ON q.id=g.id AND q.user_id=app.owner_id AND q.key_id=g.key_id
                LEFT JOIN hs_mm.reservations r ON r.request_id=q.id AND r.task_id=g.task_id
                LEFT JOIN hs_mm.task_control c ON c.task_id=r.task_id
                LEFT JOIN hs_mm.attempts a ON a.request_id=q.id
                LEFT JOIN generate_task_outputs o ON o.generation_task_pk=r.task_id
                LEFT JOIN hs_mm.cost_receipts b ON b.attempt_id=a.id WHERE app.owner_id=%s
            """,
                [uid],
            )
            n = 1 + captured
            assert cur.fetchone() == (n, 0, n, n, n, n, int(captured), int(captured))


def _round(groups, family):
    requests = [[(caller, f"burst-order-{i}") for i, caller in enumerate(group)] for group in groups]
    outcomes = _concurrent([req for group in requests for req in group], lambda req: _limited(req, family))
    winners, losers = [], []
    for i, group in enumerate(requests):
        replies = outcomes[i * WIDTH : (i + 1) * WIDTH]
        (winner,) = [result for result in replies if result is not None]
        assert winner.created and winner.quoted_points == 13
        winners.append(winner)
        losers.append(group[replies.index(None)])

    # A timeout after provider acceptance must not refund early. Four workers
    # race the decisive failure; stale leases cannot write another terminal event.
    claims = _concurrent(winners, _timeout)
    _audit(groups, family=family)
    for committed in _compete(claims, _fail):
        assert sum(committed) == 1
    _audit(groups, family=family, refunded=True)

    # Retry exactly one rejected token per owner with the restored budget.
    # The resulting generation and the concurrent success notifications each win once.
    second = []
    for replies in _compete(losers, _submit):
        assert sum(r.created for r in replies) == 1
        assert len({(r.request_id, r.task_id, r.task_number) for r in replies}) == 1
        second.append(next(r for r in replies if r.created))
    ready = _concurrent(second, lambda t: stage_success(t, f"ok-{t.task_id}"))
    for committed in _compete(ready, _deliver):
        assert sum(committed) == 1
    _audit(groups, family=family, refunded=True, captured=True)


def contend(count, waves):
    for wave in range(waves):
        for family in (False, True):
            _round(_accounts(count, wave, family), family)
    accounts = 2 * count * waves
    rejects = count * waves * (WIDTH - 1)
    return dict(
        clients=count * WIDTH,
        contenders_per_account=WIDTH,
        accounts=accounts,
        initial_submissions=accounts * WIDTH,
        insufficient_funds=rejects,
        over_key_budget=rejects,
        accepted_before_timeout=accounts,
        confirmed_failures=accounts,
        released_points=accounts * 13,
        recovered_orders=accounts,
        admission_replays=accounts * (WIDTH - 1),
        stale_terminal_writes_rejected=accounts * 2 * (WIDTH - 1),
        net_points=accounts * 7,
        frozen_points=0,
        audit_mismatches=0,
    )
