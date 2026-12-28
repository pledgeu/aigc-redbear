from types import SimpleNamespace

import pytest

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


@pytest.mark.parametrize("charged", [0, 7, 10])
def test_audit_interrupted_chat_requires_consistent_manual_receipt(charged):
    task = build_task(status="failed", quoted_point=10, cost_point=charged)
    task.error_code = "CHAT_INTERRUPTED_BILLED" if charged else "CHAT_INTERRUPTED_REFUNDED"
    receipt = {
        "cost_source": "manual_supplier_receipt",
        "reconciliation_receipt_id": "receipt-0001",
        "charged_point": charged,
        "quoted_point": 10,
    }
    task.pricing_snapshot = {"settlement_result": receipt}
    reservation = build_transaction("task_cost", -10)
    reservation.metadata = {"status": "settled", "charged_point": charged}
    transactions = [reservation]
    if charged < 10:
        transactions.append(build_transaction("task_adjustment", 10 - charged))
    assert GenerationBillingAuditService.audit_task(task, transactions) == []

    receipt["charged_point"] = 11
    issues = GenerationBillingAuditService.audit_task(task, transactions)
    assert "invalid_chat_settlement" in {issue.code for issue in issues}

    receipt["charged_point"] = charged
    reservation.metadata["status"] = "frozen"
    issues = GenerationBillingAuditService.audit_task(task, transactions)
    assert "invalid_chat_settlement" in {issue.code for issue in issues}


def test_user_audit_detects_account_level_balance_mismatches(monkeypatch) -> None:
    from applications.hidata_backend.hidata_common_backend.src.service import billing_read_snapshot

    monkeypatch.setattr(billing_read_snapshot, "connection", SimpleNamespace(in_atomic_block=True))
    task = build_task(status="pending", quoted_point=10, cost_point=0)
    cost_transaction = build_transaction("task_cost", -10)
    cost_transaction.balance_after = 90

    monkeypatch.setattr(
        BillingMapper,
        "read_point_account",
        lambda _user_id: SimpleNamespace(balance=95, frozen_balance=7),
    )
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

    assert issue_codes == {"frozen_balance_mismatch", "balance_after_mismatch"}
