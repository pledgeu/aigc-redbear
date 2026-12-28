"""Fixtures and isolated PostgreSQL clients for the two load scenarios."""

from datetime import timedelta
from decimal import Decimal
from functools import partial
from uuid import uuid4

from .. import stages


def login():
    """A private client connection per thread, without the fixture owner's privileges."""
    from django.db import connection, connections

    db = connections["default"].copy(alias="default")
    db.settings_dict.update(
        USER="hs_load_client",
        OPTIONS={
            "options": "-c search_path=pg_catalog,hs_mm_access,hidata_common,pg_temp "
            "-c lock_timeout=10000 -c statement_timeout=20000"
        },
    )
    connections["default"] = db
    with connection.cursor() as cur:
        cur.execute("""SELECT current_user, session_user, current_database(), rolsuper, rolbypassrls,
                       pg_has_role(current_user,'hs_mm_pilot','USAGE'), current_setting('listen_addresses'),
                       inet_server_addr()
                       FROM pg_roles WHERE rolname=current_user""")
        assert cur.fetchone() == (
            "hs_load_client",
            "hs_load_client",
            stages.DB,
            False,
            False,
            True,
            "",
            None,
        )
        assert connection.connection.info.host == db.settings_dict["HOST"]


def enqueue(task_id):
    from django.utils.timezone import now
    from ..gateway import worker

    return worker.enqueue(task_id, deadline_at=now() + timedelta(minutes=10))


def create_accounts(count, *, prefix="offline", credit=1000, limit=Decimal(10)):
    from django.db import transaction

    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
        PointTransaction,
        UserPointAccount,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
        OpenApiKey,
        OpenApiKeyBudget,
        OpenApplication,
    )
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_common_backend.src.service.open_platform_service import Caller

    owners = []
    with transaction.atomic():
        for number in range(count):
            user = User.objects.create(account=f"{prefix}-{number}", password_hash="!")
            UserPointAccount.objects.create(user=user, balance=credit)
            PointTransaction.objects.create(
                user=user,
                transaction_no=f"{prefix}-grant-{number}",
                transaction_type="admin_adjust",
                change_amount=credit,
                balance_after=credit,
            )
            app = OpenApplication.objects.create(owner=user, name="isolated")
            budget = OpenApiKeyBudget.objects.create(application=app, spend_limit_cny=limit)
            key = OpenApiKey.objects.create(
                application=app,
                budget=budget,
                name="isolated",
                prefix="test",
                digest=uuid4().hex + uuid4().hex,
            )
            owners.append(Caller(user.pk, app.pk, key.pk))
    return owners


def stage_success(ticket, job):
    from ..gateway import billing, worker

    claim = worker.claim(ticket.task_id)
    assert claim.work == "submit" and not worker.claim(ticket.task_id)
    worker.record_outcome(claim, state="accepted", upstream_id=job)
    poll = worker.claim(ticket.task_id)
    assert poll.work == "poll" and poll.upstream_id == job
    worker.record_outcome(poll, state="succeeded")
    store = worker.claim(ticket.task_id)
    assert store.work == "store"
    obj = worker.prepare_output(store, role="result", mime="image/png", size=128)
    settle = partial(
        billing.settle,
        items=(
            billing.Item("in", "prompt", "text"),
            billing.Item("out", "result", "image", width_px=1024, height_px=1024, quality="hd"),
        ),
        receipt=billing.Receipt(job, "USD", Decimal(".005"), Decimal(7)),
    )
    return store, obj, settle
