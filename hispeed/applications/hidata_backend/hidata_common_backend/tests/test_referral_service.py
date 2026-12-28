# ruff: noqa: E402
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from applications.hidata_backend.hidata_common_backend.src.service import (
    referral_service as service,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def order(rate="25", prior=False):
    return SimpleNamespace(
        id=2,
        user_id=7,
        amount=Decimal("29.00"),
        currency="CNY",
        metadata={
            "referral": {
                "company_code": "qa",
                "recipient_user_id": 9,
                "rate_percent": rate,
            }
        },
        save=Mock(),
    )


@pytest.mark.parametrize(
    "months,period", [(1, "monthly"), (3, "quarterly"), (12, "yearly"), (2, None)]
)
def test_legacy_plan_period_snapshot(monkeypatch, months, period):
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
        UserProfile,
    )

    query = Mock()
    query.filter.return_value.first.return_value = SimpleNamespace(
        metadata={"referral": {"channel_code": "QA"}}
    )
    monkeypatch.setattr(UserProfile, "objects", query)
    monkeypatch.setattr(
        service,
        "find_company",
        lambda _: {"code": "QA", "company_name": "QA", "recipient_user_id": 9},
    )
    monkeypatch.setattr(
        service,
        "read_policy",
        lambda: {
            "revision": 1,
            "rates": {
                "basic-monthly": "25",
                "basic-quarterly": "20",
                "basic-yearly": "15",
            },
        },
    )
    item = SimpleNamespace(
        user_id=1,
        metadata={},
        order_type="plan_purchase",
        product_snapshot={
            "features": {"membership_tier": "basic", "duration_months": months}
        },
    )
    result = service.referral_snapshot(item)
    assert result["billing_period"] == period
    assert result["rate_percent"] == (
        {"monthly": "25", "quarterly": "20", "yearly": "15"}.get(period, "0")
    )


@pytest.mark.parametrize(
    "prior,expected,status", [(False, "7.25", "pending"), (True, "0.00", "ineligible")]
)
def test_first_payment_commission_and_duplicate_idempotency(
    monkeypatch, prior, expected, status
):
    query = Mock()
    query.filter.return_value = query
    query.exclude.return_value = query
    query.exists.return_value = prior
    monkeypatch.setattr(service.Order, "objects", query)
    item = order()
    now = datetime.now(UTC)
    service.record_first_payment_commission(item, now)
    assert item.metadata["commission"]["amount"] == expected
    assert item.metadata["commission"]["status"] == status
    service.record_first_payment_commission(item, now)
    assert item.save.call_count == 1


def test_refund_cancels_ledger_without_restoring_first_eligibility():
    item = order()
    item.metadata["commission"] = {
        "status": "pending",
        "amount": "7.25",
        "first_payment": True,
    }
    service.cancel_commission(item)
    assert item.metadata["commission"]["status"] == "cancelled"
    assert item.metadata["commission"]["first_payment"]
    service.cancel_commission(item)
    assert item.save.call_count == 1


def test_registration_binding_preserves_existing_membership_and_is_immutable(
    monkeypatch,
):
    company = {"code": "QA", "company_name": "QA公司", "recipient_user_id": 9}
    monkeypatch.setattr(service, "find_company", lambda code: company)
    profile = SimpleNamespace(
        user_id=7, metadata={"membership": {"tier": "advanced"}}, save=Mock()
    )
    service.bind_registration(profile, "QA")
    assert profile.metadata["membership"]["tier"] == "advanced"
    assert profile.metadata["referral"]["recipient_user_id"] == 9
    service.bind_registration(profile, "other")
    assert profile.save.call_count == 1
    monkeypatch.setattr(service, "find_company", lambda code: None)
    with pytest.raises(BusinessException):
        service.bind_registration(SimpleNamespace(user_id=7, metadata={}, save=Mock()), "invalid")


def test_unconfigured_policy_never_imports_source_financial_rates(monkeypatch):
    query = Mock()
    query.filter.return_value.first.return_value = None
    monkeypatch.setattr(service.SystemConfig, "objects", query)
    assert set(service.read_policy()["rates"].values()) == {"0"}

@pytest.mark.parametrize('months,period,rate', [(1, 'monthly', '25'), (3, 'quarterly', '20'), (12, 'yearly', '15')])
def test_active_member_recharge_retains_period_for_commission(monkeypatch, months, period, rate):
    from applications.hidata_backend.hidata_common_backend.src.service import membership_service as membership
    profile_query = Mock()
    profile_query.filter.return_value.first.return_value = SimpleNamespace(metadata={'referral': {'channel_code': 'QA'}})
    monkeypatch.setattr(membership.UserProfile, 'objects', profile_query)
    subscription_query = Mock()
    subscription_query.select_related.return_value.filter.return_value.order_by.return_value.first.return_value = SimpleNamespace(
        metadata={}, expired_at=datetime(2099, 1, 1, tzinfo=UTC),
        plan=SimpleNamespace(features={'membership_tier': 'basic', 'duration_months': months}),
    )
    monkeypatch.setattr(membership.UserSubscription, 'objects', subscription_query)
    monkeypatch.setattr(service, 'find_company', lambda _: {'code': 'QA', 'company_name': 'QA', 'recipient_user_id': 9})
    monkeypatch.setattr(service, 'read_policy', lambda: {'revision': 1, 'rates': {'basic-monthly': '25', 'basic-quarterly': '20', 'basic-yearly': '15'}})
    tag = membership.membership_for_user(7)
    item = SimpleNamespace(user_id=7, metadata={'membership': tag}, order_type='point_recharge')
    quote = service.referral_snapshot(item)
    assert tag['billing_period'] == period
    assert quote['rate_percent'] == '5'

@pytest.mark.parametrize('tier', ['none', 'basic', 'advanced'])
def test_new_company_recharge_is_five_percent_independent_of_membership(monkeypatch, tier):
    from applications.hidata_backend.hidata_common_backend.src.model.users_model import UserProfile
    manager = Mock()
    manager.filter.return_value.first.return_value = SimpleNamespace(metadata={'referral': {'channel_code': 'QA'}})
    monkeypatch.setattr(UserProfile, 'objects', manager)
    monkeypatch.setattr(service, 'find_company', lambda _: {'code': 'QA', 'company_name': 'QA', 'recipient_user_id': 9})
    monkeypatch.setattr(service, 'read_policy', lambda: {'revision': 1, 'rates': {'basic-monthly': '25'}})
    quote = service.referral_snapshot(SimpleNamespace(user_id=7, order_type='point_recharge', metadata={'membership': {'tier': tier, 'billing_period': 'monthly'}}))
    assert quote['rate_percent'] == '5'
    assert quote['eligibility'] == 'every_recharge'
    assert quote['basis'] == 'paid_cny'


@pytest.mark.parametrize('paid,expected', [('50.00', '2.5000'), ('45.00', '2.2500'), ('0.01', '0.0005')])
def test_each_new_recharge_records_five_percent_without_payout_or_replay(monkeypatch, paid, expected):
    query = Mock()
    query.filter.return_value = query
    query.exclude.return_value = query
    query.exists.return_value = True
    monkeypatch.setattr(service.Order, 'objects', query)
    item = order(rate='5')
    item.amount = Decimal(paid)
    item.order_type = 'point_recharge'
    item.metadata['referral'].update(eligibility='every_recharge', basis='paid_cny')
    service.record_first_payment_commission(item, datetime.now(UTC))
    assert item.metadata['commission']['amount'] == expected
    assert item.metadata['commission']['status'] == 'pending'
    assert item.metadata['commission']['settlement_method'] == 'undecided'
    service.record_first_payment_commission(item, datetime.now(UTC))
    assert item.save.call_count == 1


def test_allocator_retries_collisions_including_disabled_company_aliases(monkeypatch):
    manager = Mock()
    monkeypatch.setattr(service.SystemConfig, "objects", manager)
    monkeypatch.setattr(service.secrets, "choice", lambda alphabet: "A")
    monkeypatch.setattr(service.secrets, "randbelow", Mock(side_effect=[7, 8]))
    lookup = Mock(side_effect=[{"code": "LEGACY", "invite_code": "AA007", "enabled": False}, None])
    monkeypatch.setattr(service, "find_company", lookup)
    assert service.generate_company_invite_code() == "AA008"
    assert [call.kwargs for call in lookup.call_args_list] == [{"active_only": False}] * 2
    manager.select_for_update.return_value.get.assert_called_once()


def test_allocator_reports_capacity_retry_failure(monkeypatch):
    monkeypatch.setattr(service.SystemConfig, "objects", Mock())
    monkeypatch.setattr(service, "find_company", lambda *args, **kwargs: {"code": "occupied"})
    with pytest.raises(BusinessException) as error:
        service.generate_company_invite_code()
    assert error.value.status_code == 503
