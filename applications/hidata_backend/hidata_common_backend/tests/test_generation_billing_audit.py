from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    setup_django,
)

setup_django()

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (  # noqa: E402
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (  # noqa: E402
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (  # noqa: E402
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.service import (  # noqa: E402
    billing_read_snapshot,
)
from applications.hidata_backend.hidata_common_backend.src.service.generation_billing_audit import (  # noqa: E402
    GenerationBillingAuditService,
)


def build_task(*, status: str, quoted_point: int, cost_point: int):
    return SimpleNamespace(
        id=101,
        task_id="GT-AUDIT-101",
        status=status,
        quoted_point=quoted_point,
        cost_point=cost_point,
    )


def build_transaction(transaction_type: str, change_amount: int):
    return SimpleNamespace(
        related_id=101,
        transaction_type=transaction_type,
        change_amount=change_amount,
    )


def test_success_task_with_refunded_difference_is_consistent() -> None:
    task = build_task(status="success", quoted_point=10, cost_point=8)
    transactions = [
        build_transaction("task_cost", -10),
        build_transaction("task_adjustment", 2),
    ]

    assert GenerationBillingAuditService.audit_task(task, transactions) == []


def test_audit_detects_historical_charge_above_quote() -> None:
    task = build_task(status="success", quoted_point=10, cost_point=15)
    transactions = [
        build_transaction("task_cost", -10),
        build_transaction("task_adjustment", -5),
    ]

    issues = GenerationBillingAuditService.audit_task(task, transactions)
    issue_codes = {issue.code for issue in issues}

    assert "cost_exceeds_quote" in issue_codes


def test_audit_detects_missing_failure_refund() -> None:
    task = build_task(status="failed", quoted_point=10, cost_point=0)
    transactions = [build_transaction("task_cost", -10)]

    issues = GenerationBillingAuditService.audit_task(task, transactions)

    assert {issue.code for issue in issues} == {"refund_transaction_count_mismatch"}


def test_user_audit_detects_account_level_balance_mismatches(monkeypatch) -> None:
    task = build_task(status="pending", quoted_point=10, cost_point=0)
    cost_transaction = build_transaction("task_cost", -10)
    cost_transaction.balance_after = 90

    cursor = Mock()
    monkeypatch.setattr(
        billing_read_snapshot,
        "connection",
        SimpleNamespace(
            in_atomic_block=False, vendor="postgresql", cursor=lambda: nullcontext(cursor)
        ),
    )
    monkeypatch.setattr(billing_read_snapshot.transaction, "atomic", nullcontext)
    accounts = Mock()
    accounts.filter.return_value.first.return_value = SimpleNamespace(
        balance=95, frozen_balance=7
    )
    monkeypatch.setattr(UserPointAccount, "objects", accounts)
    monkeypatch.setattr(
        BillingMapper,
        "list_generation_point_transactions",
        lambda **_: [cost_transaction],
    )
    monkeypatch.setattr(
        BillingMapper,
        "get_latest_point_transaction",
        lambda _user_id: cost_transaction,
    )
    monkeypatch.setattr(
        GenerationMapper,
        "list_user_tasks_for_billing_audit",
        lambda **_: [task],
    )
    monkeypatch.setattr(
        GenerationMapper,
        "sum_user_active_quoted_points",
        lambda _user_id: 10,
    )

    result = GenerationBillingAuditService.audit_user(user_id=2)
    issue_codes = {issue["code"] for issue in result["issues"]}

    cursor.execute.assert_called_once_with(
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    )
    accounts.filter.assert_called_once_with(user_id=2)
    accounts.select_for_update.assert_not_called()
    assert issue_codes == {"frozen_balance_mismatch", "balance_after_mismatch"}


def test_point_transaction_page_breaks_timestamp_ties_by_id() -> None:
    query = BillingMapper.list_point_transactions(user_id=2, offset=20, limit=10).query
    assert query.order_by == ("-created_at", "-id")
    assert (query.low_mark, query.high_mark) == (20, 30)
