"""Run alone with --noconftest. All rows live on the temporary test socket."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import runpy
from threading import Barrier
from uuid import uuid4

from django.db import IntegrityError, connection, connections, transaction
from django.test.utils import CaptureQueriesContext
import pytest


seedance = runpy.run_path(str(Path(__file__).with_name("check_seedance_replay_postgres.py")))
fixture = seedance["fixture"]
platform = seedance["platform"]
seedance_db = seedance["seedance_db"]


@pytest.fixture
def submit(platform, seedance_db, monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import UserPointAccount
    from applications.hidata_backend.hidata_common_backend.src.schema.pricing_schema import GlobalPricingPolicySchema
    from applications.hidata_backend.hidata_common_backend.src.service import membership_points_service, storage_quota_service
    from applications.hidata_backend.hidata_common_backend.src.service.generation_service import GenerateService, redis_util
    from applications.hidata_backend.hidata_common_backend.src.service.pricing_service import PricingService

    monkeypatch.setattr(PricingService, "_load_global_policy", lambda: GlobalPricingPolicySchema(
        point_value_cny="0.01", target_margin_rate="0.5", usd_cny_rate="7"))
    monkeypatch.setattr(GenerateService, "_validate_generation_entitlement", lambda _: {})
    monkeypatch.setattr(storage_quota_service, "ensure_storage_available", lambda *_: None)
    monkeypatch.setattr(membership_points_service, "sync_account", lambda account: account)
    locks, sent = [], []
    monkeypatch.setattr(redis_util, "acquire_lock", lambda **kw: locks.append("acquire") or "test")
    monkeypatch.setattr(redis_util, "release_lock", lambda **kw: locks.append("release") or True)
    monkeypatch.setattr(GenerateService, "dispatch_task", lambda task_pk: sent.append(task_pk))

    def account(balance=10000):
        owner = fixture["caller"](platform)
        wallet = UserPointAccount.objects.create(user_id=owner.user_id, balance=balance)
        key = platform.issue_key(owner, "offline")
        return platform.authenticate(key["secret"]), wallet

    body = platform.GenerationRequest(model=seedance_db.MODEL_ID, prompt="paper boat",
                                      parameters={"duration": 4, "resolution": "480p"})
    return account, body, sent, locks


def test_independent_owners_compete_on_one_publication_and_replay_once(platform, submit):
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction
    account, body, sent, locks = submit
    pairs = [account() for _ in range(6)]
    start = Barrier(len(pairs) * 2, timeout=15)

    def send(caller):
        try:
            start.wait()
            with CaptureQueriesContext(connection) as trace:
                response = platform.create(caller, body, "same-on-every-account")
            return response, len(trace)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(len(pairs) * 2) as pool:
        rows = list(pool.map(send, [caller for caller, _ in pairs] * 2))
    print("new/replay statement counts", sorted(count for _, count in rows), "Redis lock calls", len(locks))
    assert len(set(sent)) == len(sent) == len(pairs)
    for index, (caller, wallet) in enumerate(pairs):
        first, second = rows[index][0], rows[index + len(pairs)][0]
        assert first == second
        link = platform.OpenGeneration.objects.get(application_id=caller.app_id)
        assert link.task_id in sent and link.task.user_id == caller.user_id
        assert platform.tasks.number(link.task) == first["task_id"]
        assert link.task.idempotency_key == "open:" + str(link.pk)
        assert PointTransaction.objects.filter(user_id=caller.user_id).count() == 1
        wallet.refresh_from_db()
        assert (wallet.balance, wallet.frozen_balance) == (10000 - first["quoted_points"], first["quoted_points"])
    assert not locks


def test_failed_freeze_does_not_consume_reservation(platform, submit):
    account, body, sent, _ = submit
    caller, wallet = account(0)
    with pytest.raises(platform.BusinessException) as failure:
        platform.create(caller, body, "retry-after-recharge")
    assert failure.value.status_code == 402
    assert not sent and not platform.OpenGeneration.objects.filter(application_id=caller.app_id).exists()
    assert not platform.GenerateTask.objects.filter(user_id=caller.user_id).exists()
    wallet.balance = 10000
    wallet.save(update_fields=["balance"])
    first = platform.create(caller, body, "retry-after-recharge")
    assert first == platform.create(caller, body, "retry-after-recharge")
    assert len(sent) == 1


def test_waiter_takes_over_rolled_back_reservation(platform, submit):
    account, body, sent, _ = submit
    owner, wallet = account()
    caller = platform.Caller(owner.user_id, owner.app_id)
    with ThreadPoolExecutor(1) as pool:
        with transaction.atomic():
            rolled_back = platform.create(caller, body, "retry-after-rollback")
            waiter = fixture["competing_transaction"](
                pool, platform.create, caller, body, "retry-after-rollback")
            assert not sent
            transaction.set_rollback(True)
        committed = waiter.result(timeout=5)
    link = platform.OpenGeneration.objects.get(application_id=caller.app_id)
    assert sent == [link.task_id]
    assert committed["task_id"] != rolled_back["task_id"]
    assert committed["source"] == "playground" and link.key_id is None
    assert platform.get(caller, committed["task_id"]) == committed
    wallet.refresh_from_db()
    assert wallet.frozen_balance == committed["quoted_points"]
    assert wallet.balance + wallet.frozen_balance == 10000


def test_task_key_collision_never_attaches_unrelated_task(platform, submit, monkeypatch):
    account, body, sent, _ = submit
    caller, wallet = account()
    reservation = uuid4()
    monkeypatch.setattr(platform, "uuid4", lambda: reservation)
    existing = platform.GenerateTask.objects.create(
        user_id=caller.user_id, task_type="text_to_video", status="success",
        idempotency_key=f"open:{reservation}", **{platform.tasks.NUMBER_FIELD: "GT" + uuid4().hex})
    with pytest.raises(IntegrityError):
        platform.create(caller, body, "unused-client-key")
    assert not sent and not platform.OpenGeneration.objects.filter(application_id=caller.app_id).exists()
    assert platform.GenerateTask.objects.get(user_id=caller.user_id).pk == existing.pk
    wallet.refresh_from_db()
    assert (wallet.balance, wallet.frozen_balance) == (10000, 0)
