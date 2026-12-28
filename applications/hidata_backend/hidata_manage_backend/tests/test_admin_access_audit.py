from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.utils.security import require_admin
from applications.hidata_backend.hidata_manage_backend.src.service.billing_service import BillingManageService
from applications.hidata_backend.hidata_common_backend.src.utils import admin_access


@pytest.fixture(autouse=True)
def allowed_accounts(monkeypatch):
    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", frozenset({"site_admin", "operator", "Mixed_Case"}))


@pytest.mark.parametrize("account", ["site_admin", "operator", "Mixed_Case"])
def test_allowed_admin_accounts(account):
    user = SimpleNamespace(id=3, account=account, username="管理员", role="admin", status=1)
    with patch("applications.hidata_backend.hidata_manage_backend.src.utils.security.User") as model:
        model.objects.filter.return_value.first.return_value = user
        assert require_admin(3).account == account


@pytest.mark.parametrize("account,role,status", [
    ("boss", "super_admin", 1), ("someone", "admin", 1),
    ("site_admin", "user", 1), ("site_admin", "admin", 2),
    ("SITE_ADMIN", "admin", 1),
])
def test_role_display_name_and_inactive_accounts_cannot_bypass_allowlist(account, role, status):
    user = SimpleNamespace(id=3, account=account, username="site_admin", role=role, status=status)
    with patch("applications.hidata_backend.hidata_manage_backend.src.utils.security.User") as model:
        model.objects.filter.return_value.first.return_value = user
        with pytest.raises(HTTPException) as exc:
            require_admin(3)
        assert exc.value.status_code == 403


def test_missing_identity_is_unauthorized():
    with patch("applications.hidata_backend.hidata_manage_backend.src.utils.security.User") as model:
        model.objects.filter.return_value.first.return_value = None
        with pytest.raises(HTTPException) as exc:
            require_admin(3)
        assert exc.value.status_code == 401


def test_three_character_super_admin_passes_exact_allowlist(monkeypatch, app_mode):
    from applications.hidata_backend.hidata_manage_backend.src.controller.auth_controller import current_admin

    monkeypatch.setattr(admin_access, "ADMIN_ACCOUNTS", frozenset({"Ops"}))
    user = SimpleNamespace(id=4, account="Ops", username="", role="super_admin", status=1)
    with patch("applications.hidata_backend.hidata_manage_backend.src.utils.security.User") as model:
        model.objects.filter.return_value.first.return_value = user
        data = current_admin.__wrapped__(require_admin(4)).data
        assert data == {"id": 4, "account": "Ops", "username": "Ops", "role": "super_admin"}
        user.account = "ops"
        with pytest.raises(HTTPException) as exc:
            require_admin(4)
        assert exc.value.status_code == 403


@pytest.mark.parametrize("role", ["admin", "super_admin"])
def test_admin_credentials_cannot_be_modified_via_customer_api(role, app_mode):
    from applications.hidata_backend.hidata_manage_backend.src.service.user_service import UserManageService
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

    with patch("applications.hidata_backend.hidata_manage_backend.src.service.user_service.User") as model:
        model.objects.select_for_update.return_value.filter.return_value.first.return_value = SimpleNamespace(role=role)
        with pytest.raises(BusinessException) as exc:
            UserManageService._editable_user(4)
        assert exc.value.status_code == 409


def test_invitation_rejects_privileged_roles_and_invalid_accounts(app_mode):
    from secrets import token_hex
    from pydantic import ValidationError
    from applications.hidata_backend.hidata_manage_backend.src.schema import UserInviteSchema

    body = {"account": "abc", "temporary_password": token_hex(12)}
    assert UserInviteSchema(**body).role == "user"
    assert body["temporary_password"] not in repr(UserInviteSchema(**body))
    for invalid in (
        {"account": "ab"}, {"account": "a b"}, {"account": "a\nb"},
        {"role": "super_admin"}, {"role": "admin"}, {"status": 1},
        {"initial_points": -1}, {"initial_points": True}, {"initial_points": 2**63},
        {"temporary_password": " " * 16},
    ):
        with pytest.raises(ValidationError):
            UserInviteSchema(**{**body, **invalid})


def test_disabled_payment_and_sms_endpoints_do_not_affect_account_and_history_routes(app_mode):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from applications.hidata_backend.hidata_manage_backend.src.controller import admin_routers

    app = FastAPI()
    for router in admin_routers:
        app.include_router(router)
    paths = app.openapi()["paths"]
    for path in ("/users/invite", "/billing/point-transactions/adjust", "/billing/orders", "/membership/definitions"):
        assert f"/api/admin{path}" in paths
    app.dependency_overrides[require_admin] = lambda: SimpleNamespace(user_id=1)
    with TestClient(app) as client:
        assert client.get("/api/admin/sms/overview").status_code == 404
        for path in ("/billing/payments/sample/reconcile", "/billing/orders/sample/refund", "/membership/finance-settlement"):
            assert client.post(f"/api/admin{path}", json={}).status_code == 404


@pytest.mark.parametrize("operator", [None, {"id": 3, "account": "site_admin", "username": "原昵称"}])
def test_point_detail_uses_historical_actor_snapshot(operator):
    txn = SimpleNamespace(id=7, user=SimpleNamespace(account="customer"), transaction_no="ADJ7",
        transaction_type="admin_adjust", related_type="admin", related_id=None,
        change_amount=100, balance_after=150, description="补偿", created_at=None,
        metadata={"operator": operator} if operator else {})
    result = BillingManageService.serialize_point_txn(txn)
    assert result["operator"] == operator
    assert result["balance_before"] == 50
    assert result["balance"] == 150
