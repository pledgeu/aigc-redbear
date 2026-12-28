"""Django and PostgreSQL rollout checks. Only loaded by the isolated verifier."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Barrier
from unittest import TestCase
from unittest.mock import patch

from django.db import DatabaseError, connection, connections, transaction

from ..tests import world


def query(stmt, *args, many=False):
    with connection.cursor() as cur:
        cur.execute(stmt, args)
        if cur.description:
            return cur.fetchall() if many else cur.fetchone()


def choose(token, uid=1, app=world.APP, kid=world.KEY):
    return query(
        "SELECT hs_mm.rollout_writer(1,%s,%s,%s,%s)",
        uid,
        app,
        kid,
        sha256(token.encode()).hexdigest(),
    )[0]


def change(version, stage, evidence, actor=2):
    return query(
        "SELECT hs_mm.change_rollout(1,%s,%s,%s,%s)", version, stage, actor, evidence
    )[0]


def race():
    barrier = Barrier(2)

    def compete(n):
        try:
            barrier.wait(timeout=10)
            return change(0, 1, f"start-{n}")
        except DatabaseError as exc:
            if "Stale or skipped" not in str(exc):
                raise
            return 0
        finally:
            connections.close_all()

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(compete, range(2))) == [0, 1]


def cohort():
    from ..gateway import billing
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import (
        Caller,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        PointTransaction,
        UserPointAccount,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
        User,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenApplication,
        OpenApiKeyBudget,
        OpenApiKey,
    )

    n = 1000
    # Explicit lab grant. The migration itself gives no existing principal access.
    query("GRANT SELECT ON hs_mm.rollout_plans,hs_mm.rollout_members TO hs_mm_pilot")
    query(
        "GRANT EXECUTE ON FUNCTION hs_mm.rollout_writer(bigint,bigint,uuid,uuid,text) TO hs_mm_pilot"
    )
    with (
        TestCase().assertRaisesRegex(
            DatabaseError, "permission denied for function change_rollout"
        ),
        transaction.atomic(),
    ):
        query("SET LOCAL ROLE hs_mm_pilot")
        change(0, 1, "unauthorized")
    users = User.objects.bulk_create(
        [User(account=f"trial-{i}", password_hash="!") for i in range(n)]
    )
    apps = OpenApplication.objects.bulk_create(
        [OpenApplication(owner=u, name="roster") for u in users]
    )
    limits = OpenApiKeyBudget.objects.bulk_create(
        [OpenApiKeyBudget(application=a, spend_limit_cny=5) for a in apps]
    )
    keys = OpenApiKey.objects.bulk_create(
        [
            OpenApiKey(
                application=a,
                budget=b,
                name="test",
                digest=sha256(str(a.pk).encode()).hexdigest(),
                prefix="test",
            )
            for a, b in zip(apps, limits)
        ]
    )
    ids = [u.pk for u in users]

    def enroll(values):
        return query(
            "SELECT hs_mm.plan_rollout(1,%s::bigint[],now()+interval '2 hours',2)",
            values,
        )

    for invalid in [ids[:99], ids + [ids[0]], ids + [2]]:
        with TestCase().assertRaises(DatabaseError):
            enroll(invalid)
    enroll(ids)
    assert choose("excluded") == "legacy"
    with TestCase().assertRaises(DatabaseError):
        choose("wrong-key", ids[0], apps[0].pk, keys[1].pk)
    with TestCase().assertRaises(DatabaseError):
        change(0, 5, "skip")
    with TestCase().assertRaises(DatabaseError):
        change(0, 1, "user", 1)
    # A genuine MM order and a prior legacy order must keep their original writer.
    order = world.submit("prior")
    assert choose("prior") == "replay_mm"
    assert billing.release(order.request_id, "test_release") == "released"
    query(
        """INSERT INTO hidata_common.open_generations(id,application_id,key_id,public_model,source,
             idempotency_digest,request_hash,snapshot,created_at)
             VALUES(gen_random_uuid(),%s,%s,'x','api',%s,%s,'{}',now())""",
        world.APP,
        world.KEY,
        sha256(b"old").hexdigest(),
        "b" * 64,
    )

    def selected():
        return {
            uid
            for (uid,) in query(
                """SELECT m.user_id FROM hs_mm.rollout_members m
            JOIN hidata_common.open_applications a ON a.owner_id=m.user_id
            JOIN hidata_common.open_api_keys k ON k.application_id=a.id
            WHERE m.capability_id=1 AND hs_mm.rollout_writer(1,m.user_id,a.id,k.id,repeat('e',64))='mm'""",
                many=True,
            )
        }

    assert selected() == set()
    race()
    previous = set()
    replays = []
    for version, stage in enumerate([1, 5, 20, 100], 1):
        if version > 1:
            assert change(version - 1, stage, f"evidence-{stage}") == version
        current = selected()
        assert (
            previous < current
            and current == selected()
            and len(current) == n * stage // 100
        )
        assert choose("prior") == "replay_mm" and choose("old") == "replay_legacy"
        assert choose("excluded") == "legacy"
        # Submit one newly included user through the actual gateway at each stage.
        # No enqueue hook means this request remains safely unsubmitted.
        index = ids.index(min(current - previous))
        u, app, key = users[index], apps[index], keys[index]
        caller = Caller(u.pk, app.pk, key.pk)
        token = f"ramp-stage-{stage}"
        UserPointAccount.objects.create(user=u, balance=50)
        PointTransaction.objects.create(
            user=u,
            transaction_no=f"start-{stage}",
            transaction_type="admin_adjust",
            change_amount=50,
            balance_after=50,
        )
        with transaction.atomic():
            query("SET LOCAL ROLE hs_mm_pilot")
            query("SET LOCAL search_path=pg_catalog,hs_mm_access,hidata_common,pg_temp")
            assert query(
                "SELECT current_user,rolsuper FROM pg_roles WHERE rolname=current_user"
            ) == ("hs_mm_pilot", False)
            assert choose(token, u.pk, app.pk, key.pk) == "mm"
            ticket = world.submit(token, caller=caller)
            assert ticket.created and ticket.quoted_points == 13
        if stage == 1:
            # A missing control record for a held order blocks promotion.
            with TestCase().assertRaisesRegex(DatabaseError, "outstanding risk"):
                change(version, 5, "blocked")
        assert billing.release(ticket.request_id, "pre_dispatch_test") == "released"
        assert UserPointAccount.objects.get(user=u).balance == 50
        replays.append((token, caller, ticket))
        print("PASS", stage, "percent:", len(current), "distinct stable users")
        previous = current
    assert change(4, 5, "lower") == 5 and len(selected()) == 50
    assert change(5, 0, "stop") == 6 and not selected()
    for token, caller, ticket in replays:
        assert (
            choose(token, caller.user_id, caller.app_id, caller.key_id) == "replay_mm"
        )
        replay = world.submit(token, caller=caller)
        assert not replay.created and replay.request_id == ticket.request_id
        assert query(
            "SELECT count(*) FROM hs_mm.reservation_events WHERE request_id=%s",
            ticket.request_id,
        ) == (2,)
    assert choose("prior") == "replay_mm"
    assert query("SELECT count(*) FROM hs_mm.rollout_changes") == (7,)
    with TestCase().assertRaises(DatabaseError):
        change(6, 1, "stop")
    with TestCase().assertRaises(DatabaseError):
        query("DELETE FROM hs_mm.rollout_members WHERE capability_id=1")
    print(
        "PASS fail closed on skipped step, stale approval, key mismatch, repeated report; rollback and writer affinity"
    )


def errors():
    from ..canary import entry
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_errors import (
        OpenError,
    )

    for msg, expected in [
        ("insufficient available or frozen points", 402),
        ("key_spend_limit_exceeded", 402),
        ("unexpected provider status", 503),
    ]:

        def fail(*args):
            query("DO $$ BEGIN RAISE EXCEPTION '" + msg + "'; END $$")

        with patch.object(entry, "_create", fail), patch.object(entry.LOG, "error"):
            with TestCase().assertRaises(OpenError) as err:
                entry.create(
                    None, None, None, request_fingerprint=None, require_chat=False
                )
            assert err.exception.status == expected
    print(
        "PASS 402 only for known insufficient funds and budget errors, unrelated P0001 remains 503"
    )


def run():
    assert query(
        "SELECT current_database(),current_setting('listen_addresses'),inet_server_addr()"
    ) == ("hsmm_lab_django", "", None)
    errors()
    cohort()
    from . import seedance

    seedance.exercise()
