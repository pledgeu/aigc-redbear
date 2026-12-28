# ruff: noqa: E402
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()
from django.db.backends.base.base import BaseDatabaseWrapper

from applications.hidata_backend.hidata_common_backend.src.service import (
    membership_points_service as points,
)
from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
    MembershipTag,
    add_months,
    period_points,
    prd_plans,
)


@pytest.fixture(autouse=True)
def forbid_external_database(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Tests must never open any database connection")

    monkeypatch.setattr(BaseDatabaseWrapper, "ensure_connection", blocked)


def test_prd_catalog_and_team_seats():
    plans = {p["code"]: p for p in prd_plans(team_seats=8)}
    assert plans["basic-monthly"]["price_amount"] == 29
    assert len(plans) == 9
    assert plans["advanced-monthly"]["monthly_points"] == 13600
    assert plans["basic-quarterly"]["features"]["total_points"] == 8690
    assert plans["basic-yearly"]["features"]["total_points"] == 38985
    assert plans["advanced-yearly"]["features"]["total_points"] == 176985
    assert plans["team-yearly"]["features"]["total_points"] == 247135 * 8
    assert plans["team-yearly"]["price_amount"] == 2149 * 8
    assert plans["team-quarterly"]["price_amount"] == 597 * 8
    assert plans["team-quarterly"]["features"]["total_points"] == 65670 * 8
    for plan in plans.values():
        total = plan["features"]["total_points"]
        months = plan["features"]["duration_months"]
        grants = [period_points(total, months, i) for i in range(months)]
        assert sum(grants) == total
        assert max(grants) - min(grants) <= 1
        assert grants[0] == plan["monthly_points"]


def test_channel_requires_both_code_and_name_and_cannot_set_acl():
    with pytest.raises(ValidationError):
        MembershipTag(sales_channel="channel")
    with pytest.raises(ValidationError):
        MembershipTag(role="admin")
    assert (
        MembershipTag(
            sales_channel="channel", channel_code="agency-1", channel_name="渠道甲"
        ).tier
        == "none"
    )


def test_month_boundaries_include_leap_year():
    start = datetime(2024, 1, 31, tzinfo=UTC)
    assert add_months(start, 1).day == 29
    assert add_months(start, 2).day == 31
    assert add_months(datetime(2024, 2, 29, tzinfo=UTC), 24).day == 28


class Row(SimpleNamespace):
    def save(self, **kwargs):
        pass


class Query(list):
    def order_by(self, *args):
        return self

    def exists(self):
        return bool(self)

    def values_list(self, field, flat=False):
        return [getattr(x, field) for x in self]


class Ledger:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def filter(self, **filters):
        rows = self.rows
        for field, value in filters.items():
            path = field.split("__")
            op = (
                path.pop() if path[-1] in {"gt", "lt", "isnull", "startswith"} else "eq"
            )

            def matches(row):
                current = row
                for part in path:
                    current = (
                        current.get(part)
                        if isinstance(current, dict)
                        else getattr(current, part, None)
                    )
                if op == "eq":
                    return current == value
                if op == "isnull":
                    return (current is None) == value
                if current is None:
                    return False
                if op == "gt":
                    return current > value
                if op == "lt":
                    return current < value
                return current.startswith(value)

            rows = list(filter(matches, rows))
        return Query(rows)

    def get(self, **filters):
        return self.filter(**filters)[0]

    def create(self, **data):
        row = Row(id=len(self.rows) + 1, **data)
        self.rows.append(row)
        return row


def test_monthly_grants_expire_and_repeated_reads_are_idempotent(monkeypatch):
    start = datetime(2026, 1, 31, tzinfo=UTC)
    order = Row(
        id=7,
        user_id=1,
        status="paid",
        subject="年费",
        metadata={
            "benefit_schedule": {
                "starts_at": start.isoformat(),
                "months": 12,
                "monthly_points": 2871,
                "issued": [],
            }
        },
    )
    ledger = Ledger()
    monkeypatch.setattr(points.PointTransaction, "objects", ledger)
    monkeypatch.setattr(points.Order, "objects", Ledger([order]))
    account = Row(user_id=1, balance=500, frozen_balance=0)
    points.sync_account(account, start)
    assert account.balance == 3371
    points.sync_account(account, start)
    assert account.balance == 3371
    points.sync_account(account, add_months(start, 1))
    assert account.balance == 3371
    assert (
        len([x for x in ledger.rows if x.transaction_type.startswith("membership_")])
        == 2
    )
    # Skipping months must not accumulate already-expired benefits.
    points.sync_account(account, add_months(start, 5))
    assert account.balance == 3371
    points.sync_account(account, add_months(start, 12))
    assert account.balance == 500


def test_task_refund_keeps_original_expiry_and_cannot_restore_twice(monkeypatch):
    expiry = datetime(2026, 2, 1, tzinfo=UTC)
    ledger = Ledger()
    lot = ledger.create(
        user_id=1, change_amount=100, metadata=points.lot_metadata(100, expiry)
    )
    monkeypatch.setattr(points.PointTransaction, "objects", ledger)
    cost = Row(
        user_id=1,
        change_amount=-80,
        related_type="generate_task",
        related_id=8,
        metadata={},
    )
    points.track_transaction(cost)
    ledger.create(**vars(cost))
    assert lot.metadata["lot_remaining"] == 20
    refund = Row(
        user_id=1,
        change_amount=30,
        related_type="generate_task",
        related_id=8,
        metadata={},
    )
    points.track_transaction(refund)
    ledger.create(**vars(refund))
    assert lot.metadata["lot_remaining"] == 50
    second = Row(
        user_id=1,
        change_amount=50,
        related_type="generate_task",
        related_id=8,
        metadata={},
    )
    points.track_transaction(second)
    ledger.create(**vars(second))
    assert lot.metadata["lot_remaining"] == 100
    assert lot.metadata["lot_expires_at"] == expiry.isoformat()
    points.track_transaction(
        Row(
            user_id=1,
            change_amount=10,
            related_type="generate_task",
            related_id=8,
            metadata={},
        )
    )
    assert lot.metadata["lot_remaining"] == 100


def test_expiring_restored_lot_can_create_multiple_expiry_events(monkeypatch):
    now = datetime(2026, 2, 1, tzinfo=UTC)
    ledger = Ledger()
    lot = ledger.create(
        user_id=1, change_amount=100, metadata=points.lot_metadata(20, now)
    )
    monkeypatch.setattr(points.PointTransaction, "objects", ledger)
    monkeypatch.setattr(points.Order, "objects", Ledger())
    account = Row(user_id=1, balance=30)
    points.sync_account(account, now)
    assert account.balance == 10
    lot.metadata["lot_remaining"] = 80
    account.balance += 80
    points.sync_account(account, now)
    assert account.balance == 10
    expiries = [
        x for x in ledger.rows if getattr(x, "transaction_type", "") == "points_expired"
    ]
    assert len(expiries) == 2
    assert all(x.related_id is None for x in expiries)


def test_mixed_reservation_releases_untagged_tail_before_expiring_lots(monkeypatch):
    ledger = Ledger()
    expiry = datetime(2026, 2, 1, tzinfo=UTC)
    lot = ledger.create(user_id=1, change_amount=50, metadata=points.lot_metadata(50, expiry))
    monkeypatch.setattr(points.PointTransaction, "objects", ledger)

    def post(kind, value):
        entry = Row(user_id=1, change_amount=value, related_type="generate_task", related_id=9,
                    transaction_type=kind, metadata={})
        points.track_transaction(entry)
        return ledger.create(**vars(entry))

    cost = post("task_cost", -80)
    assert cost.metadata["untagged_points"] == 30
    first = post("task_adjustment", 20)
    assert first.metadata["reservation_id"] == cost.id
    assert first.metadata["untagged_returns"] == [{"cost_id": cost.id, "points": 20}]
    assert lot.metadata["lot_remaining"] == 0
    second = post("task_refund", 60)
    assert second.metadata["untagged_returns"] == [{"cost_id": cost.id, "points": 10}]
    assert second.metadata["point_returns"] == [{"cost_id": cost.id, "lot_id": lot.id, "points": 50}]
    assert lot.metadata == points.lot_metadata(50, expiry)


@pytest.mark.parametrize("remaining,owner", [(60, 1), (60, 2), (61, 1), (59, 1), (60.5, 1), ("60", 1)])
def test_order_refund_only_reverses_whole_matching_batches(monkeypatch, remaining, owner):
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import BusinessException

    ledger = Ledger()
    grant = ledger.create(user_id=1, related_type="order", related_id=7, change_amount=60,
                          metadata={"lot_remaining": remaining})
    monkeypatch.setattr(points.PointTransaction, "objects", ledger)
    wallet = Row(user_id=owner, balance=100)
    order = Row(id=7, user_id=1, order_no="order7")
    if remaining == 60 and owner == 1:
        points.refund_paid_lots(order, wallet)
        assert wallet.balance == 40 and grant.metadata["lot_remaining"] == 0
        assert ledger.rows[-1].metadata["lot_reversals"] == [{"lot_id": grant.id, "points": 60}]
    else:
        with pytest.raises(BusinessException) as error:
            points.refund_paid_lots(order, wallet)
        assert error.value.status_code == 409
        assert wallet.balance == 100 and grant.metadata["lot_remaining"] == remaining
        assert len(ledger.rows) == 1
