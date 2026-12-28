from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_manage_backend.src.utils.security import require_admin
from applications.hidata_backend.hidata_manage_backend.src.service.billing_service import BillingManageService
from applications.hidata_backend.hidata_common_backend.src.utils.admin_access import ADMIN_ACCOUNTS


@pytest.mark.parametrize("account", sorted(ADMIN_ACCOUNTS))
def test_allowed_admin_accounts(account):
    user = SimpleNamespace(id=3, account=account, username="管理员", role="admin", status=1)
    with patch("applications.hidata_backend.hidata_manage_backend.src.utils.security.User") as model:
        model.objects.filter.return_value.first.return_value = user
        assert require_admin(3).account == account


@pytest.mark.parametrize("account,role,status", [
    ("hms_boss", "super_admin", 1), ("someone", "admin", 1),
    ("hms_cjk", "user", 1), ("hms_cjk", "admin", 2),
    ("HMS_CJK", "admin", 1),
])
def test_role_display_name_and_inactive_accounts_cannot_bypass_allowlist(account, role, status):
    user = SimpleNamespace(id=3, account=account, username="hms_cjk", role=role, status=status)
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


@pytest.mark.parametrize("operator", [None, {"id": 3, "account": "hms_cjk", "username": "原昵称"}])
def test_point_detail_uses_historical_actor_snapshot(operator):
    txn = SimpleNamespace(id=7, user=SimpleNamespace(account="customer"), transaction_no="ADJ7",
        transaction_type="admin_adjust", related_type="admin", related_id=None,
        change_amount=100, balance_after=150, description="补偿", created_at=None,
        metadata={"operator": operator} if operator else {})
    result = BillingManageService.serialize_point_txn(txn)
    assert result["operator"] == operator
    assert result["balance_before"] == 50
    assert result["balance"] == 150
