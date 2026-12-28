import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.service.manage_service import (
    ManageService,
)
from applications.hidata_backend.hidata_common_backend.tests.test_hispeed_registration import (
    browser, environment, site,  # noqa: F401
)


def _user(**overrides):
    base = {
        "id": 1,
        "account": "hms_boss",
        "username": "老板",
        "role": "admin",
        "status": 1,
        "created_at": datetime(2026, 8, 1, tzinfo=timezone.utc),
        "last_login_at": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


class SerializeUserTest(unittest.TestCase):
    def test_user_normal_emap_disabled_false(self):
        user = _user()
        user.profile = SimpleNamespace(email="boss@example.com")
        result = ManageService.serialize_user(user, 1200)
        self.assertFalse(result["disabled"])
        self.assertEqual(result["points_balance"], 1200)
        self.assertEqual(result["email"], "boss@example.com")
        self.assertEqual(result["created_at"], "2026-08-01 08:00:00")

    def test_user_disabled_when_status_not_one(self):
        user = _user(status=2)
        user.profile = SimpleNamespace(email=None)
        result = ManageService.serialize_user(user, 0)
        self.assertTrue(result["disabled"])

    def test_user_no_profile_email_empty(self):
        user = _user()
        user.profile = None
        result = ManageService.serialize_user(user, 0)
        self.assertEqual(result["email"], "")


class SerializePlanTest(unittest.TestCase):
    def test_plan_maps_existing_fields_only(self):
        plan = SimpleNamespace(
            code="pro",
            name="专业套餐",
            description="desc",
            monthly_points=3000,
            features={"billing_period": "quarterly", "total_points": 9000},
            price_amount=Decimal("499.00"),
            currency="CNY",
            max_concurrent_tasks=10,
            max_tasks_per_day=None,
            status=1,
            created_at=None,
            updated_at=None,
        )
        result = ManageService.serialize_plan(plan)
        self.assertEqual(result["points"], 3000)
        self.assertEqual(result["price"], 499.0)
        self.assertTrue(result["enabled"])
        self.assertEqual(result["features"], plan.features)
        self.assertNotIn("duration_days", result)

    def test_plan_disabled_when_status_3(self):
        plan = SimpleNamespace(
            code="x",
            name="x",
            description=None,
            monthly_points=0,
            features={},
            price_amount=Decimal(0),
            currency="CNY",
            max_concurrent_tasks=1,
            max_tasks_per_day=None,
            status=3,
            created_at=None,
            updated_at=None,
        )
        self.assertTrue(ManageService.serialize_plan(plan)["enabled"] is False)


class SerializeOtherTest(unittest.TestCase):
    def test_point_transaction(self):
        txn = SimpleNamespace(
            id=7,
            transaction_no="PT-7", transaction_type="generation_charge",
            related_type="generate_task", related_id=42, metadata={"task_no": "GT-42"},
            user=SimpleNamespace(account="writer_zhao"),
            change_amount=-80,
            balance_after=9700,
            description="文本生成 ×10",
            created_at=datetime(2026, 8, 18, 11, 47, tzinfo=timezone.utc),
        )
        r = ManageService.serialize_point_txn(txn)
        self.assertEqual(r["account"], "writer_zhao")
        self.assertEqual(r["change"], -80)
        self.assertEqual(r["balance"], 9700)
        self.assertEqual(r["reason"], "文本生成 ×10")
        self.assertEqual(r["transaction_no"], "PT-7")
        self.assertEqual(r["task_no"], "GT-42")
        self.assertEqual(r["related_id"], 42)

    def test_order(self):
        order = SimpleNamespace(
            order_no="O20260818001",
            user=SimpleNamespace(account="hms_cjk"),
            amount=Decimal("499.00"),
            status="paid",
            grant_points=3000,
            created_at=datetime(2026, 8, 18, 10, 2, tzinfo=timezone.utc),
            paid_at=None,
        )
        r = ManageService.serialize_order(order)
        self.assertEqual(r["amount"], 499.0)
        self.assertEqual(r["points"], 3000)
        self.assertEqual(r["status"], "paid")

    def test_operation_account_from_user_then_username(self):
        op = SimpleNamespace(
            id=1,
            user_id=5,
            user=SimpleNamespace(account="hms_boss"),
            username="老板",
            action="order.refund",
            description="退款订单 O1",
            created_at=datetime(2026, 8, 18, 15, 20, tzinfo=timezone.utc),
        )
        r = ManageService.serialize_operation(op)
        self.assertEqual(r["account"], "hms_boss")
        self.assertEqual(r["action"], "order.refund")

        op_no_user = SimpleNamespace(
            id=2,
            user_id=None,
            user=None,
            username="headless",
            action="x",
            description=None,
            created_at=datetime(2026, 8, 18, tzinfo=timezone.utc),
        )
        self.assertEqual(
            ManageService.serialize_operation(op_no_user)["account"], "headless"
        )

    def test_config_value_json_serialized_to_string(self):
        cfg = SimpleNamespace(
            config_key="quote_discount",
            config_value={"v": 0.9},
            description="折扣",
            updated_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
        )
        r = ManageService.serialize_config(cfg)
        self.assertEqual(r["key"], "quote_discount")
        self.assertEqual(r["value"], '{"v": 0.9}')

    @patch(
        "applications.hidata_backend.hidata_common_backend.src.service.model_access_service.read_access"
    )
    def test_provider_and_model(self, access):
        access.return_value.model_dump.return_value = {}
        provider = SimpleNamespace(
            id=1, code="sts", name="Sonic", provider_type="video", status=1
        )
        r = ManageService.serialize_provider(provider)
        self.assertTrue(r["enabled"])

        model = SimpleNamespace(
            id=1,
            code="m1",
            name="模型",
            model_type="video",
            provider=provider,
            input_types=["text"],
            output_types=["video"],
            default_params={"steps": 25},
            pricing_config={"per_unit": 0.01},
            status=1,
            created_at=None,
        )
        m = ManageService.serialize_model(model)
        self.assertEqual(m["provider_code"], "sts")
        self.assertEqual(m["output_types"], ["video"])
        self.assertEqual(m["default_params"], {"steps": 25})
        self.assertEqual(m["pricing_config"], {"per_unit": 0.01})

        empty = SimpleNamespace(
            id=2,
            code="m2",
            name="模型2",
            model_type="image",
            provider=None,
            input_types=None,
            output_types=None,
            default_params=None,
            pricing_config=None,
            status=1,
            created_at=None,
        )
        e = ManageService.serialize_model(empty)
        self.assertEqual(e["provider_code"], "")
        self.assertEqual(e["default_params"], {})

    def test_format_time_none_is_empty(self):
        self.assertEqual(ManageService.format_time(None), "")
        self.assertEqual(
            ManageService.format_time(datetime(2026, 8, 1, 2, 0, tzinfo=timezone.utc)),
            "2026-08-01 10:00:00",
        )

    def test_page_clip(self):
        self.assertEqual(ManageService.page_clip([1, 2, 3, 4], 2, 2), [3, 4])
        self.assertEqual(ManageService.page_clip([1, 2, 3, 4], 0, 3), [1, 2, 3])


if __name__ == "__main__":
    unittest.main()


class AdminCredentialContractTest(unittest.TestCase):
    def test_invitation_uses_requested_password(self):
        from applications.hidata_backend.hidata_manage_backend.src.service import user_service as module
        from applications.hidata_backend.hidata_manage_backend.src.schema.manage import UserInviteSchema
        body = UserInviteSchema(account="invite-test", temporary_password="chosen-password")
        user = Mock(id=7)
        with (
            patch.object(module.transaction, "atomic"),
            patch.object(module.UserMapper, "get_user_by_account", return_value=None),
            patch.object(module.UserMapper, "create_user", return_value=user),
            patch.object(module.UserMapper, "create_user_profile"),
            patch.object(module, "User"), patch.object(module, "UserProfile"),
            patch.object(module, "UserPointAccount"),
            patch.object(module.BillingMapper, "create_point_account"),
            patch.object(module, "generate_password_hash", return_value="hashed") as hashing,
            patch.object(module.UserManageService, "serialize_user", return_value={"id": 7}),
        ):
            module.UserManageService.invite_user.__wrapped__(account=body.account, temporary_password=body.temporary_password, username=None, email=None, role="user", initial_points=0, admin=SimpleNamespace(user_id=1, account="hms_cjk", username="cjk"))
        hashing.assert_called_once_with("chosen-password")

    def test_reset_revokes_existing_sessions(self):
        from applications.hidata_backend.hidata_manage_backend.src.service import user_service as module
        user = Mock(id=7)
        with patch.object(module.UserMapper, "get_user_by_id", return_value=user), patch.object(module.AuthSessionService, "revoke_all") as revoke:
            module.UserManageService.reset_user_password.__wrapped__(7, "replacement-password")
        revoke.assert_called_once_with(user_id=7, reason="admin_password_reset")


@pytest.mark.parametrize("initial_points", [0, 75])
def test_invited_user_can_read_wallet_on_first_login(site, environment, initial_points):
    from django.db import connection
    from applications.hidata_backend.hidata_common_backend.src.controller.billing_controller import billing_router
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction, UserPointAccount
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog
    from applications.hidata_backend.hidata_manage_backend.src.controller.users_controller import router
    from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity, require_admin

    with connection.schema_editor() as editor:
        editor.create_model(OperationLog)
    site.include_router(router)
    site.include_router(billing_router)
    site.dependency_overrides[require_admin] = lambda: AdminIdentity(environment.user.id, "operator", "Operator", "admin")
    credentials = {"account": "invited", "password": "offline-password"}
    with browser(site) as operator, browser(site) as customer:
        result = operator.post("/api/admin/users/invite", json={
            "account": credentials["account"], "temporary_password": credentials["password"],
            "initial_points": initial_points,
        })
        assert result.status_code == 200
        uid = result.json()["data"]["id"]
        assert customer.post("/api/auth/login", json=credentials).status_code == 200
        overview = customer.get("/api/billing/points/overview")
        assert overview.status_code == 200
        assert overview.json() == {"balance": initial_points, "frozen_balance": 0, "total_consumed": 0}
        assert UserPointAccount.objects.get(user_id=uid).balance == initial_points
        transactions = PointTransaction.objects.filter(user_id=uid)
        if initial_points:
            grant = transactions.get()
            assert (grant.transaction_type, grant.change_amount, grant.balance_after) == ("admin_grant", 75, 75)
        else:
            assert not transactions.exists()


def test_invitation_creates_only_usable_login_names(site, environment):
    from django.db import connection
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
    from applications.hidata_backend.hidata_manage_backend.src.controller.users_controller import router
    from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity, require_admin

    with connection.schema_editor() as editor:
        editor.create_model(OperationLog)
    site.include_router(router)
    site.dependency_overrides[require_admin] = lambda: AdminIdentity(environment.user.id, "operator", "Operator", "admin")
    password = "offline-password"
    with browser(site) as operator, browser(site) as customer:
        def invite(name, points=75):
            return operator.post("/api/admin/users/invite", json={
                "account": name, "temporary_password": password, "initial_points": points,
            })

        for invalid in ("ab", " user", "user ", "us\ner"):
            assert invite(invalid).status_code == 422
            assert not User.objects.filter(account=invalid).exists()
        for points in (True, 2**63):
            assert invite("invalid_credit", points).status_code == 422
            assert not User.objects.filter(account="invalid_credit").exists()
        name = "x" * 100
        result = invite(name)
        assert result.status_code == 200
        assert result.json()["data"]["username"] == name[:50]
        assert customer.post("/api/auth/login", json={"account": name, "password": password}).status_code == 200


def test_admin_adjustment_replays_one_receipt_and_audit_per_intent(site, environment):
    from django.db import connection
    from applications.hidata_backend.hidata_common_backend.src.model.billing_model import PointTransaction, UserPointAccount
    from applications.hidata_backend.hidata_common_backend.src.model.system_model import OperationLog
    from applications.hidata_backend.hidata_manage_backend.src.controller.billing_controller import router
    from applications.hidata_backend.hidata_manage_backend.src.utils import AdminIdentity, require_admin

    with connection.schema_editor() as editor:
        editor.create_model(OperationLog)
    site.include_router(router)
    user = environment.user
    site.dependency_overrides[require_admin] = lambda: AdminIdentity(user.id, user.account, "Operator", "admin")
    wallet = UserPointAccount.objects.get(user=user)
    initial = wallet.balance
    path = "/api/admin/billing/point-transactions/adjust"
    body = {"account": user.account, "change_amount": 25, "reason": "补偿"}
    headers = {"Idempotency-Key": "adjustment-1"}
    with browser(site) as client:
        first = client.post(path, json=body, headers=headers)
        assert first.status_code == 200
        receipt = first.json()["data"]
        replay = client.post(path, json=body, headers=headers)
        assert replay.status_code == 200 and replay.json()["data"]["id"] == receipt["id"]
        for edit in ({"reason": "退回"}, {"change_amount": -25}, {"account": "other"}):
            assert client.post(path, json={**body, **edit}, headers=headers).status_code == 409
        assert client.post(path, json=body, headers={"Idempotency-Key": ""}).status_code == 400
        assert client.post(path, json={**body, "change_amount": True}).status_code == 422
        assert client.post(path, json={**body, "change_amount": 2**63 - 1}).status_code == 400
        wallet.refresh_from_db()
        assert wallet.balance == initial + 25
        assert PointTransaction.objects.filter(transaction_type="admin_adjust").count() == 1
        assert OperationLog.objects.filter(action="points.adjust").count() == 1
        # A new intent and the original headerless admin page still work.
        assert client.post(path, json=body, headers={"Idempotency-Key": "adjustment-2"}).status_code == 200
        assert client.post(path, json={**body, "change_amount": "25"}).status_code == 200
        assert client.post(path, json=body, headers=headers).json()["data"]["balance"] == receipt["balance"]
        wallet.refresh_from_db()
        assert wallet.balance == initial + 75
        assert OperationLog.objects.filter(action="points.adjust").count() == 3
