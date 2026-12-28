"""Synthetic transactions for exercise.py. No external queues, gateway calls or uploads."""

from datetime import timedelta
from decimal import Decimal
import secrets
from types import SimpleNamespace
from unittest.mock import patch

from django.db import connection, transaction
from django.test.utils import override_settings
from django.utils.timezone import now

from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
    GenerationMapper as Gen,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.files_mapper import FileMapper
from applications.hidata_backend.hidata_common_backend.src.model.ai_model import AiProvider, AiModel
from applications.hidata_backend.hidata_common_backend.src.model.auth_session_model import AuthSession
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    Payment,
    UserPointAccount,
    PointTransaction,
)
from applications.hidata_backend.hidata_common_backend.src.model.files_model import File
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
    GenerateTaskOutput,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_platform_model import (
    OpenApplication,
    OpenApplicationFile,
    OpenGeneration,
    OpenModelPublication,
)
from applications.hidata_backend.hidata_common_backend.src.model.open_webhook_model import OpenWebhookConfig
from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.model.system_model import SystemConfig
from applications.hidata_backend.hidata_common_backend.src.model.provider_balance_model import (
    ProviderBalanceAccount,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentSuccessNotificationSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service import (
    open_publications as publications,
    open_platform_service as api,
    open_webhook_service as hooks,
    open_publication_version_service as versions,
    open_inference_registry as registry,
    membership_points_service as membership,
    generation_points as points,
)
from applications.hidata_backend.hidata_common_backend.src.service.provider_balance_service import (
    ProviderBalanceService,
)
from applications.hidata_backend.hidata_common_backend.src.service.assets_service import AssetService
from applications.hidata_backend.hidata_common_backend.src.service.payment_service import PaymentService
from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService
from applications.hidata_backend.hidata_manage_backend.src.service.billing_service import BillingManageService
from applications.hidata_backend.hidata_manage_backend.src.service.admin_audit_service import (
    record_admin_audit,
)
from applications.hidata_backend.hidata_manage_backend.src.utils.security import require_admin
from applications.hidata_backend.hidata_common_backend.src.service.storage_quota_service import save_new_file
from scripts.bootstrap import ensure_registration_plan


@override_settings(PROVIDER_BALANCE_ALERT_EMAIL="")
def live_paths(switch):
    with connection.cursor() as cur:
        cur.execute("SELECT current_database(),current_setting('listen_addresses'),inet_server_addr()")
        if cur.fetchone() != ("hsmm_canary", "", None):
            raise RuntimeError("Requires private fixture cluster")

    switch("admin")
    ensure_registration_plan()
    admin = User.objects.create(account="lab-admin", username="Lab", role="admin", password_hash="!")
    actor = require_admin(admin.pk)
    assert actor.user_id == admin.pk
    invited = UserManageService.invite_user(
        account="fixture",
        temporary_password=secrets.token_hex(10) + "7rA",
        username="Demo",
        email=None,
        role="user",
        initial_points=0,
        admin=actor,
    )
    user = User.objects.get(pk=invited["id"])
    for replay in (False, True):
        _, seen = BillingManageService.adjust_points(
            "fixture", 100, "synthetic", admin=actor, idempotency_key="trial-credit"
        )
        assert seen is replay
    record_admin_audit(actor, action="synthetic", resource_type="trial")
    provider = AiProvider.objects.create(code="fixture", name="Fixture", provider_type="image")
    model = AiModel.objects.create(
        provider=provider,
        code="sample",
        name="Sample",
        model_type="image",
        input_types=["text"],
        output_types=["image"],
    )
    pub = OpenModelPublication.objects.create(
        public_id="sample", model=model, display_name="Sample", task_type="text_to_image", enabled=True
    )
    versions.record_initial(pub)
    SystemConfig.objects.create(config_key="test_fixture", config_value={"x": True})
    ProviderBalanceAccount.objects.create(code=provider.code, name=provider.name, tracking_started_at=now())
    print("PASS admin invite, idempotent points, audit and model publication")

    switch("api")
    ensure_registration_plan()
    session = AuthSession.objects.create(
        user=user, refresh_token_hash="0" * 64, last_seen_at=now(), expires_at=now() + timedelta(minutes=2)
    )
    session.version += 1
    session.save(update_fields=["version"])
    app = OpenApplication.objects.create(owner=user, name="Fixture")
    issued = api.issue_key(api.Caller(user.pk, app.pk), "demo", Decimal("2.00"))
    caller = api.authenticate(issued["secret"])
    assert caller.key_id == issued["id"]
    with transaction.atomic():
        current = publications.find(pub.public_id, lock=True)
        registry.pin_release(current)
    with transaction.atomic():
        record = save_new_file(
            File(
                user=user,
                file_type="image",
                file_name="trial.png",
                storage_path="tmp/upload",
                status=0,
                file_size=32,
            )
        )
        record.status = 1
        record.metadata = {"direct_upload": {"verified": True}}
        record.checksum = "c" * 64
        record.save(update_fields=["checksum", "metadata", "status"])
        OpenApplicationFile.objects.get_or_create(file=record, defaults={"application_id": app.pk})
    order = Order.objects.create(
        user=user,
        order_no="synthetic-order",
        order_type="point_recharge",
        subject="Trial",
        amount=1,
        grant_points=100,
    )
    payment = Payment.objects.create(
        payment_no="fixture-payment", order=order, user=user, amount=1, channel="alipay"
    )
    notification = PaymentSuccessNotificationSchema(
        channel="alipay",
        amount=Decimal(1),
        payment_no=payment.payment_no,
        third_party_trade_no="fixture-ref",
        currency="CNY",
    )
    for _ in range(2):
        PaymentService.settle_payment_success(notification)
    assert UserPointAccount.objects.get(user=user).balance == 200
    assert PointTransaction.objects.filter(user=user, related_type="order", related_id=order.id).count() == 1
    OpenWebhookConfig.objects.create(
        application=app, version=1, url="https://test.invalid/", enabled=True, encrypted_key="synthetic"
    )
    with transaction.atomic():
        task = GenerateTask.objects.create(
            user=user, model=model, task_type="text_to_image", task_id="GT-trial", quoted_point=11
        )
        link = OpenGeneration.objects.create(
            task=task,
            application=app,
            key_id=caller.key_id,
            public_model=pub.public_id,
            idempotency_digest="1" * 64,
            request_hash="2" * 64,
            source="api",
        )
        points.freeze_points(task)
        hooks.reserve(link)
    print(
        "PASS API session, key authentication, version lock, upload metadata, simulated payment replay and hold"
    )

    switch("worker")
    started = now()
    assert Gen.claim_task_for_execution(task.pk, started, claim_started_at=started) == 1
    with transaction.atomic():
        task = GenerateTask.objects.select_related("model__provider").get(pk=task.pk)
        assert Gen.lock_execution_claim(task.pk, started)
        image = save_new_file(
            File(
                user=user,
                file_type="image",
                file_name="trial.png",
                storage_path="tmp/trial",
                status=0,
                file_size=32,
            )
        )
        GenerateTaskOutput.objects.create(task=task, user=user, file=image, output_type="image")
        assert Gen.delete_task_outputs(task.pk, user.pk) == 1
        GenerateTaskOutput.objects.create(task=task, user=user, file=image, output_type="image")
        assert FileMapper.mark_file_uploaded(user.pk, image.pk) == 1
        assert len(AssetService.create_task_assets(task)) == 1
        assert points.settle_points(task, 8) == 8
        price = {
            "settlement_result": {
                "provider_cost_cny": "0.01",
                "cost_source": "supplier_receipt",
                "usage": {"provider_name": provider.code},
            }
        }
        assert Gen.mark_task_success(task.pk, {}, 8, price, started) == 1
    assert UserPointAccount.objects.get(user=user).balance == 192
    print("PASS worker claim, output replacement, asset publication and owner settlement")

    switch("api")
    with transaction.atomic():
        failed = GenerateTask.objects.create(
            user=user, model=model, task_type="text_to_image", task_id="GT-refund", quoted_point=12
        )
        points.freeze_points(failed)
        assert Gen.mark_dispatch_failure(failed, "simulated dispatch failure") == 1
    wallet = UserPointAccount.objects.get(user=user)
    assert (wallet.balance, wallet.frozen_balance) == (180, 12)
    switch("maintenance")
    pending = Gen.get_dispatch_state(failed.pk)
    assert Gen.reserve_recovery(pending, now())
    assert Gen.mark_dispatch_success(pending, "recovery-id") == 1
    switch("worker")
    stale = now()
    assert Gen.claim_task_for_execution(failed.pk, stale, claim_started_at=stale) == 1
    with transaction.atomic():
        assert Gen.lock_execution_claim(failed.pk, stale)
        assert Gen.mark_task_failed(failed.pk, "CONTROLLED_FAILURE", "fixture") == 1
        points.refund_points(failed, "fixture")
    with transaction.atomic():
        points.refund_points(failed, "fixture")
    wallet = UserPointAccount.objects.get(user=user)
    assert (wallet.balance, wallet.frozen_balance) == (192, 0)
    assert PointTransaction.objects.filter(related_id=failed.pk, transaction_type="task_refund").count() == 1
    print("PASS dispatch retry, controlled failure, unfreeze and refund replay")

    switch("maintenance")
    assert Gen.list_dispatch_recovery_task_ids(now(), 10) == []
    assert Gen.list_provider_recovery_task_ids(now(), 10) == []
    assert ProviderBalanceService.settle()["providers"]
    messages = []
    hooks.sweep(lambda *args: messages.append(args))
    assert len(messages) == 1
    print("PASS maintenance recovery, provider balance settlement and reserved webhook lease")

    switch("webhook")
    with (
        patch.object(hooks, "_cipher", return_value=SimpleNamespace(decrypt=lambda _: b"x" * 32)),
        patch.object(hooks.transport, "post", return_value=204) as sent,
    ):
        hooks.deliver(*messages[0])
        hooks.deliver(*messages[0])
        sent.assert_called_once()
    assert hooks.OpenWebhookDelivery.objects.get(generation=link).status == "delivered"
    print("PASS delivery accounting and duplicate callback rejection (transport mocked)")

    switch("api")
    Order.objects.create(
        user=user,
        order_no="membership",
        order_type="plan_purchase",
        subject="fixture",
        status="paid",
        metadata={
            "benefit_schedule": {
                "starts_at": (now() - timedelta(days=1)).isoformat(),
                "months": 1,
                "monthly_points": 20,
            },
            "personal_referral": {"inviter_id": admin.pk, "rate": 10},
        },
    )
    switch("maintenance")
    for _ in range(2):
        membership.refresh_membership_accounts()
    assert UserPointAccount.objects.get(user=user).balance == 212
    assert UserPointAccount.objects.get(user=admin).balance == 2
    print("PASS maintenance membership sync and single inviter credit")
