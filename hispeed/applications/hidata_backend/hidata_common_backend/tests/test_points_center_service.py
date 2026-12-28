from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from applications.hidata_backend.hidata_common_backend.src.service import (
    points_center_service as module,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@pytest.mark.parametrize(
    "payment,order,credits,expected",
    [
        ("success", "paid", 5000, "credited"),
        ("success", "paid", 0, "pending_credit"),
        ("success", "expired", 0, "pending_credit"),
        ("pending", "paid", 5000, "awaiting_payment"),
        ("failed", "paid", 5000, "awaiting_payment"),
        ("success", "refunded", 5000, "refunded"),
        ("refunded", "paid", 5000, "refunded"),
    ],
)
def test_settlement_requires_payment_and_ledger_evidence(
    payment, order, credits, expected
):
    assert module.settlement_state(payment, order, credits) == expected


@pytest.fixture
def mapper(monkeypatch):
    fake = Mock()
    fake.get_user.return_value = SimpleNamespace(status=1)
    fake.get_account.return_value = SimpleNamespace(balance=1000, frozen_balance=50)
    monkeypatch.setattr(module, "_mapper", lambda: fake)
    return fake


def test_disabled_user_cannot_read_account(mapper):
    mapper.get_user.return_value.status = 2
    with pytest.raises(BusinessException) as exc:
        module.PointsCenterService.overview(7)
    assert exc.value.status_code == 403
    mapper.get_account.assert_not_called()


def test_missing_or_other_users_payment_is_not_exposed(mapper):
    mapper.payment.return_value = None
    with pytest.raises(BusinessException) as exc:
        module.PointsCenterService.payment_status(7, "PYOTHER")
    assert exc.value.status_code == 404
    mapper.payment.assert_called_once_with(7, "PYOTHER")
    mapper.credited_points.assert_not_called()


def test_overview_uses_unfiltered_account_total(mapper):
    mapper.total_consumed.return_value = 1234
    assert module.PointsCenterService.overview(7) == {
        "balance": 1000,
        "frozen_balance": 50,
        "total_consumed": 1234,
    }
    mapper.total_consumed.assert_called_once_with(7)


def test_running_task_has_no_final_charge_and_missing_model_is_safe(mapper):
    mapper.consumption.return_value = (
        [
            SimpleNamespace(
                task_id="TASK1",
                title=None,
                model=None,
                status="running",
                cost_point=500,
                quoted_point=500,
                created_at="2026-10-09T08:00:00Z",
            )
        ],
        1,
    )
    result = module.PointsCenterService.consumption(7, 20, 20, " task ")
    assert result["items"][0]["cost_point"] == 0
    assert result["items"][0]["model_name"] == "已下架模型"
    mapper.consumption.assert_called_once_with(7, 20, 20, "task")


def test_payment_status_reads_only_user_owned_ledger(mapper):
    mapper.payment.return_value = SimpleNamespace(
        payment_no="PY1",
        status="success",
        amount="50.00",
        channel="alipay",
        order=SimpleNamespace(id=42, order_no="OD1", status="paid", grant_points=5000),
    )
    mapper.credited_points.return_value = 5000
    result = module.PointsCenterService.payment_status(7, "PY1")
    assert result["settlement_status"] == "credited"
    assert result["credited_points"] == 5000
    mapper.credited_points.assert_called_once_with(7, 42, "PY1")


@pytest.mark.parametrize("minutes,expected", [(-1, "expired"), (1, "pending")])
def test_payment_polling_checks_deadline_without_mutating_the_order(mapper, minutes, expected):
    from datetime import UTC, datetime, timedelta

    order = SimpleNamespace(
        id=42, order_no="OD1", status="pending", grant_points=5000,
        expired_at=datetime.now(UTC) + timedelta(minutes=minutes),
    )
    mapper.payment.return_value = SimpleNamespace(
        payment_no="PY1", status="pending", amount="50.00", channel="alipay", order=order,
    )
    mapper.credited_points.return_value = 0
    result = module.PointsCenterService.payment_status(7, "PY1")
    assert result["order_status"] == expected
    assert result["credited_points"] == 0 and order.status == "pending"


@pytest.mark.parametrize(
    "offset,limit,keyword", [(-1, 20, ""), (0, 101, ""), (0, 20, "x" * 101)]
)
def test_invalid_pagination_rejected_before_query(mapper, offset, limit, keyword):
    with pytest.raises(BusinessException):
        module.PointsCenterService.consumption(7, offset, limit, keyword)
    mapper.consumption.assert_not_called()


def test_partial_grant_does_not_claim_full_settlement():
    assert module.settlement_state("success", "paid", 100, 5000) == "pending_credit"
    assert module.settlement_state("success", "expired", 5000, 5000) == "pending_credit"


@pytest.mark.parametrize(
    "evidence,expected", [(True, "scheduled"), (False, "pending_credit")]
)
def test_future_renewal_requires_zero_grant_ledger_evidence(mapper, evidence, expected):
    from datetime import UTC, datetime, timedelta

    mapper.payment.return_value = SimpleNamespace(
        payment_no="PY2",
        status="success",
        amount="29",
        channel="alipay",
        order=SimpleNamespace(
            id=43,
            order_no="OD2",
            status="paid",
            grant_points=3045,
            metadata={
                "benefit_schedule": {
                    "starts_at": (datetime.now(UTC) + timedelta(days=7)).isoformat()
                }
            },
        ),
    )
    mapper.credited_points.return_value = 0
    mapper.scheduled_credit_exists.return_value = evidence
    result = module.PointsCenterService.payment_status(7, "PY2")
    assert result["settlement_status"] == expected
    assert result["credited_points"] == 0


@pytest.mark.parametrize(
    "scheduled,first_granted,expected",
    [(True, True, "credited"), (False, True, "pending_credit"), (True, False, "pending_credit")],
)
def test_due_renewal_requires_matching_schedule_and_first_installment(mapper, scheduled, first_granted, expected):
    from datetime import UTC, datetime, timedelta

    mapper.payment.return_value = SimpleNamespace(
        payment_no="PY3", status="success", amount="29", channel="alipay",
        order=SimpleNamespace(
            id=44, order_no="OD3", status="paid", grant_points=3045,
            metadata={"benefit_schedule": {"starts_at": (datetime.now(UTC) - timedelta(days=1)).isoformat()}},
        ),
    )
    mapper.credited_points.return_value = 0
    mapper.scheduled_credit_exists.return_value = scheduled
    mapper.first_installment_exists.return_value = first_granted
    result = module.PointsCenterService.payment_status(7, "PY3")
    assert result["settlement_status"] == expected
    assert result["credited_points"] == (3045 if expected == "credited" else 0)
    if scheduled:
        mapper.first_installment_exists.assert_called_once_with(7, 44, "PY3", 3045)
