from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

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
    mapper.payment_credit.assert_not_called()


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


def test_consumption_excludes_canvas_saves_before_count_and_sum(monkeypatch):
    from django.db.models import Q
    from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
        setup_django,
    )

    setup_django()
    from applications.hidata_backend.hidata_common_backend.src.mapper.points_center_mapper import (
        GenerateTask,
        PointsCenterMapper,
    )

    tasks = MagicMock()
    monkeypatch.setattr(GenerateTask, "objects", tasks)
    scoped = tasks.filter.return_value
    attempts = scoped.exclude.return_value
    attempts.count.return_value = 2
    attempts.filter.return_value.aggregate.return_value = {"total": 8}

    assert PointsCenterMapper.consumption(7, 0, 20, "") == ([], 2)
    tasks.filter.assert_called_once_with(user_id=7)
    scoped.exclude.assert_called_once_with(task_type="workflow_snapshot")
    assert PointsCenterMapper.total_consumed(7) == 8
    attempts.filter.assert_called_once_with(
        Q(status="success")
        | Q(status="failed", error_code="CHAT_INTERRUPTED_BILLED", cost_point__gt=0)
    )


def test_ordinary_failures_and_cancelled_tasks_never_display_a_stale_charge(mapper):
    rows = [
        SimpleNamespace(
            task_id="GT", title="", model=None, status=status, error_code=code,
            cost_point=8, quoted_point=10, created_at="2026-10-09T08:00:00Z",
        )
        for status, code in [
            ("failed", "PROVIDER_ERROR"),
            ("failed", "CHAT_INTERRUPTED_REFUNDED"),
            ("cancelled", "CHAT_INTERRUPTED_BILLED"),
        ]
    ]
    mapper.consumption.return_value = rows, len(rows)
    page = module.PointsCenterService.consumption(7, 0, 10, "")
    assert [row["cost_point"] for row in page["items"]] == [0, 0, 0]


def test_payment_status_reads_only_user_owned_ledger(mapper):
    mapper.payment.return_value = SimpleNamespace(
        payment_no="PY1",
        status="success",
        amount="50.00",
        channel="alipay",
        order=SimpleNamespace(id=42, order_no="OD1", status="paid", grant_points=5000),
    )
    mapper.payment_credit.return_value = (5000, None)
    result = module.PointsCenterService.payment_status(7, "PY1")
    assert result["settlement_status"] == "credited"
    assert result["credited_points"] == 5000
    mapper.payment_credit.assert_called_once_with(mapper.payment.return_value)


@pytest.mark.parametrize("seconds, expected", [(-1, "expired"), (0, "expired"), (60, "pending")])
def test_checkout_expiry_is_read_only_while_gateway_is_processing(mapper, monkeypatch, seconds, expected):
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    monkeypatch.setattr(module.timezone, "now", lambda: now)
    order = SimpleNamespace(order_no="OD1", status="pending", grant_points=100,
                            expired_at=now + timedelta(seconds=seconds))
    mapper.payment.return_value = SimpleNamespace(
        payment_no="PY1", status="processing", amount="1.00", channel="alipay", order=order
    )
    mapper.payment_credit.return_value = (0, None)
    result = module.PointsCenterService.payment_status(7, "PY1")
    assert result["order_status"] == expected
    assert result["payment_status"] == "processing"
    assert result["credited_points"] == 0
    assert order.status == "pending"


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
    schedule = mapper.payment.return_value.order.metadata["benefit_schedule"]
    mapper.payment_credit.return_value = (0, schedule if evidence else None)
    result = module.PointsCenterService.payment_status(7, "PY2")
    assert result["settlement_status"] == expected
    assert result["credited_points"] == 0
