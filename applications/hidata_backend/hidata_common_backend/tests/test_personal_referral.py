from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.service import (
    personal_referral_service as referrals,
)
from applications.hidata_backend.hidata_common_backend.src.service.contact_service import (
    validate_group_qr,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.mark.parametrize(
    "kind, features, expected",
    [
        ("point_recharge", {}, 5),
        ("plan_purchase", {"billing_period": "monthly"}, 5),
        ("plan_purchase", {"billing_period": "quarterly"}, 10),
        ("plan_purchase", {"billing_period": "yearly"}, 20),
        ("plan_purchase", {"duration_months": 12}, 20),
        ("plan_purchase", {"duration_months": 2}, 0),
    ],
)
def test_rate_uses_purchased_product(kind, features, expected):
    order = SimpleNamespace(order_type=kind, product_snapshot={"features": features})
    assert referrals.reward_rate(order) == expected


def test_instalment_carries_remainder_and_replay_does_not_credit_twice(monkeypatch):
    monkeypatch.setattr(referrals, "reward_user_label", lambda user_id: f"QA user {user_id}")
    accounts = Mock()
    ledger = Mock()
    existing = Mock()
    account = SimpleNamespace(balance=289, save=Mock())
    accounts.select_for_update.return_value.get_or_create.return_value = account, False
    monkeypatch.setattr(referrals.UserPointAccount, "objects", accounts)
    monkeypatch.setattr(referrals.PointTransaction, "objects", ledger)
    monkeypatch.setattr(referrals, "reward_entries", lambda *_: existing)
    ledger.filter.return_value.aggregate.return_value = {"total": 5794}
    existing.aggregate.return_value = {"total": 289}
    existing.filter.return_value.exists.side_effect = [False, True]
    order = SimpleNamespace(
        id=15, user_id=2, metadata={"personal_referral": {"inviter_id": 1, "rate": 10}}
    )
    grant = SimpleNamespace(id=21, change_amount=2897, transaction_type="membership_02")
    referrals.credit_grant_reward(order, grant)
    referrals.credit_grant_reward(order, grant)
    assert account.balance == 579
    assert ledger.create.call_count == 1
    assert ledger.create.call_args.kwargs["change_amount"] == 290


def test_refund_preserves_other_paid_point_lots(monkeypatch):
    accounts, ledger = Mock(), Mock()
    account = SimpleNamespace(balance=200, save=Mock())
    accounts.select_for_update.return_value.get.return_value = account
    monkeypatch.setattr(referrals.UserPointAccount, "objects", accounts)
    monkeypatch.setattr(referrals.PointTransaction, "objects", ledger)
    ledger.filter.return_value.exists.return_value = False
    ledger.filter.return_value.values_list.return_value = [175]
    ledger.filter.return_value.aggregate.return_value = {"total": 50}
    order = SimpleNamespace(id=9, metadata={"personal_referral": {"inviter_id": 2}})
    with pytest.raises(BusinessException, match="财务核对"):
        referrals.reverse_order_rewards(order)
    account.save.assert_not_called()
    ledger.create.assert_not_called()


@pytest.mark.parametrize(
    "value",
    [
        "data:text/html;base64,WA==",
        "data:image/png;base64,eA==",
        "data:image/jpeg;base64,%%%",
    ],
)
def test_invalid_group_image_cannot_be_published(value):
    with pytest.raises(BusinessException):
        validate_group_qr(value)


@pytest.mark.parametrize(
    "amount,grant_points,expected", [("45.00", 6000, 450), ("50.09", 5009, 500)]
)
def test_legacy_pack_reward_keeps_quoted_ten_percent_and_ignores_package_bonus(
    monkeypatch, amount, grant_points, expected
):
    from decimal import Decimal

    monkeypatch.setattr(referrals, "reward_user_label", lambda user_id: f"QA user {user_id}")
    account = SimpleNamespace(balance=0, save=Mock())
    accounts, ledger, rewards = Mock(), Mock(), Mock()
    accounts.select_for_update.return_value.get_or_create.return_value = account, True
    rewards.filter.return_value.exists.side_effect = [False, True]
    rewards.aggregate.return_value = {"total": 0}
    ledger.filter.return_value.aggregate.return_value = {"total": grant_points}
    monkeypatch.setattr(referrals, "reward_entries", lambda *_: rewards)
    monkeypatch.setattr(referrals.UserPointAccount, "objects", accounts)
    monkeypatch.setattr(referrals.PointTransaction, "objects", ledger)
    order = SimpleNamespace(
        id=3,
        user_id=7,
        amount=Decimal(amount),
        metadata={
            "personal_referral": {"inviter_id": 2, "basis": "paid_cny", "rate": 10}
        },
    )
    grant = SimpleNamespace(id=10, change_amount=grant_points)
    referrals.credit_grant_reward(order, grant)
    referrals.credit_grant_reward(order, grant)
    assert ledger.create.call_count == 1
    assert account.balance == expected


def test_coupon_order_contract_preserves_existing_draft_hashes():
    from hashlib import sha256
    from pydantic import ValidationError
    from applications.hidata_backend.hidata_common_backend.src.schema.orders_schema import (
        OrderCreateSchema,
    )
    from applications.hidata_backend.hidata_common_backend.src.service.orders_service import (
        OrdersService,
    )

    body = {"order_type": "point_recharge", "recharge_amount": "50.00"}
    original = sha256(
        b'{"order_type":"point_recharge","plan_code":null,"recharge_amount":"50.00"}'
    ).hexdigest()
    assert OrdersService._build_request_hash(OrderCreateSchema(**body)) == original
    assert (
        OrdersService._build_request_hash(OrderCreateSchema(**body, coupon_id=1))
        != original
    )
    with pytest.raises(ValidationError):
        OrderCreateSchema(
            order_type="plan_purchase", plan_code="basic-monthly", coupon_id=1
        )


def test_new_recharge_quote_is_five_percent_and_points(monkeypatch):
    manager = Mock()
    manager.filter.return_value.values_list.return_value.first.return_value = 9
    monkeypatch.setattr(referrals.PersonalInvitation, 'objects', manager)
    order = SimpleNamespace(order_type='point_recharge', user_id=7, metadata={})
    referrals.attach_reward_policy(order)
    assert order.metadata['personal_referral'] == {
        'inviter_id': 9, 'rate': 5, 'basis': 'paid_cny', 'eligibility': 'every_recharge',
        'rule_version': 'referral-points-20261124', 'settlement_method': 'points',
    }


def test_deferred_recharge_never_mutates_inviter_wallet(monkeypatch):
    from applications.hidata_backend.hidata_common_backend.src.service import referral_service
    accounts = Mock()
    ledger = Mock()
    record = Mock()
    monkeypatch.setattr(referrals.UserPointAccount, 'objects', accounts)
    monkeypatch.setattr(referrals.PointTransaction, 'objects', ledger)
    monkeypatch.setattr(referral_service, 'record_first_payment_commission', record)
    order = SimpleNamespace(metadata={'personal_referral': {'settlement_method': 'undecided'}})
    referrals.credit_grant_reward(order, SimpleNamespace(change_amount=6000))
    record.assert_called_once()
    assert record.call_args.args[0] is order
    accounts.select_for_update.assert_not_called()
    ledger.create.assert_not_called()
