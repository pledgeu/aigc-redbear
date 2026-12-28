"""Focused regressions for paid credit arithmetic and storage admission."""
# ruff: noqa: E402
from contextlib import nullcontext
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import setup_django

setup_django()

from applications.hidata_backend.hidata_common_backend.src.model.users_model import User
from applications.hidata_backend.hidata_common_backend.src.schema.orders_schema import OrderCreateSchema
from applications.hidata_backend.hidata_common_backend.src.service import (
    membership_service, orders_service, referral_service, storage_quota_service as storage,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException


@pytest.mark.parametrize("package,amount,expected,months", [
    ("standard", "50", 5000, 24), ("bonus", "50", 6000, 3),
    ("standard", "100", 10000, 24), ("bonus", "100", 12000, 3),
    ("bonus", "0.29", 34, 3), ("bonus", "0.01", 1, 3),
])
def test_recharge_order_snapshot(monkeypatch, package, amount, expected, months):
    service = orders_service.OrdersService
    monkeypatch.setattr(membership_service, "membership_for_user", lambda _: {})
    from applications.hidata_backend.hidata_common_backend.src.service import personal_referral_service
    monkeypatch.setattr(personal_referral_service, "attach_reward_policy", lambda _: None)
    monkeypatch.setattr(referral_service, "referral_snapshot", lambda _: {})
    monkeypatch.setattr(orders_service.transaction, "atomic", nullcontext)
    monkeypatch.setattr(orders_service.OrdersMapper, "create_order", lambda order: order)
    monkeypatch.setattr(service, "_build_order_detail", lambda order: order)
    request = OrderCreateSchema(order_type="point_recharge", recharge_amount=amount, recharge_package=package)
    order = service._create_point_recharge_order(User(id=7), request, "test-key", service._build_request_hash(request))
    assert order.grant_points == expected
    assert order.product_snapshot["validity_months"] == months
    assert order.product_snapshot["recharge_package"] == package
    base_points = int(Decimal(amount) * 100)
    assert order.product_snapshot["package_base_points"] == base_points
    assert order.product_snapshot["package_bonus_points"] == expected - base_points
    assert order.metadata["points_validity"] == ("three_months" if months == 3 else "two_years")


def test_packages_have_distinct_idempotency_hashes():
    standard = OrderCreateSchema(order_type="point_recharge", recharge_amount="100")
    bonus = standard.model_copy(update={"recharge_package": "bonus"})
    assert orders_service.OrdersService._build_request_hash(standard) != orders_service.OrdersService._build_request_hash(bonus)


def test_usage_counts_pending_uploads_and_live_files_only(monkeypatch):
    query = Mock()
    query.aggregate.return_value = {"total": 4 * storage.GIB}
    file_model = Mock()
    file_model.objects.filter.return_value = query
    monkeypatch.setattr(storage, "File", file_model)
    monkeypatch.setattr(storage, "membership_for_user", lambda _: {"tier": "none", "label": "未订阅", "storage_limit_gb": 5})
    monkeypatch.setattr(storage, "is_internal_staff", lambda _: False)
    usage = storage.storage_usage(7)
    file_model.objects.filter.assert_called_once_with(user_id=7, status__in=[0, 1])
    assert usage["remaining_bytes"] == storage.GIB
    assert usage["membership_label"] == "免费用户"


def test_reservation_locks_before_check_and_does_not_save_overflow(monkeypatch):
    events = []
    remaining = 100
    monkeypatch.setattr(storage.transaction, "atomic", nullcontext)
    monkeypatch.setattr(storage, "lock_storage_owner", lambda _: events.append("lock"))
    def usage(_):
        events.append("check")
        return {"is_unlimited": False, "is_full": remaining <= 0, "remaining_bytes": remaining, "limit_gb": 5}
    monkeypatch.setattr(storage, "storage_usage", usage)
    def save():
        nonlocal remaining
        events.append("save")
        remaining -= 100
    record = SimpleNamespace(user_id=7, file_size=100, save=save)
    storage.save_new_file(record)
    with pytest.raises(BusinessException, match="升级会员"):
        storage.save_new_file(record)
    assert events == ["lock", "check", "save", "lock", "check"]


def test_expired_membership_returns_to_free_storage(monkeypatch):
    profile = Mock()
    profile.filter.return_value.first.return_value = SimpleNamespace(metadata={
        "platform_membership": {"tier": "advanced", "expires_at": "2020-01-01T00:00:00+00:00"},
    })
    subscription = Mock()
    subscription.select_related.return_value.filter.return_value.order_by.return_value.first.return_value = None
    monkeypatch.setattr(membership_service.UserProfile, "objects", profile)
    monkeypatch.setattr(membership_service.UserSubscription, "objects", subscription)
    tag = membership_service.membership_for_user(7)
    assert tag["tier"] == "none"
    assert tag["storage_limit_gb"] == 5
    assert membership_service.STORAGE_LIMITS_GB == {"none": 5, "basic": 10, "advanced": 20, "team": 30}


def test_internal_staff_bypasses_capacity_and_removal_restores_limit(monkeypatch):
    query = Mock()
    query.aggregate.return_value = {"total": 100 * storage.GIB}
    file_model = Mock()
    file_model.objects.filter.return_value = query
    monkeypatch.setattr(storage, "File", file_model)
    monkeypatch.setattr(storage, "membership_for_user", lambda _: {"tier": "none", "label": "未订阅", "storage_limit_gb": 5})
    monkeypatch.setattr(storage, "is_internal_staff", lambda _: True)
    usage = storage.storage_usage(7)
    assert usage["is_unlimited"] and not usage["is_full"]
    assert usage["limit_bytes"] is None and usage["remaining_bytes"] is None
    assert usage["used_bytes"] == 100 * storage.GIB
    storage.ensure_storage_available(7, 1000 * storage.GIB)
    with pytest.raises(BusinessException, match="文件大小"):
        storage.ensure_storage_available(7, -1)
    monkeypatch.setattr(storage, "is_internal_staff", lambda _: False)
    with pytest.raises(BusinessException, match="升级会员"):
        storage.ensure_storage_available(7, 1)
