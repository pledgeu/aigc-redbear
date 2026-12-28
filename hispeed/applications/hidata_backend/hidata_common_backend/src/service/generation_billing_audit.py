from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.generation_mapper import (
    GenerationMapper,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


@dataclass(frozen=True)
class GenerationBillingIssue:
    code: str
    message: str
    task_pk: int | None = None
    task_id: str | None = None


class GenerationBillingAuditService:
    """只读核对生成任务、积分流水和用户积分账户。"""

    ACTIVE_STATUSES = {"pending", "processing"}
    REFUNDED_STATUSES = {"failed", "cancelled"}

    @staticmethod
    def _issue(task: Any, code: str, message: str) -> GenerationBillingIssue:
        return GenerationBillingIssue(
            code=code,
            message=message,
            task_pk=int(task.id),
            task_id=str(task.task_id),
        )

    @staticmethod
    def audit_task(task: Any, transactions: list[Any]) -> list[GenerationBillingIssue]:
        """核对单个任务在当前状态下应具备的积分流水。"""
        issues: list[GenerationBillingIssue] = []
        quoted_point = int(task.quoted_point)
        cost_point = int(task.cost_point)
        status = str(task.status)
        by_type: dict[str, list[Any]] = defaultdict(list)

        for point_transaction in transactions:
            by_type[str(point_transaction.transaction_type)].append(point_transaction)

        cost_transactions = by_type["task_cost"]
        adjustment_transactions = by_type["task_adjustment"]
        refund_transactions = by_type["task_refund"]

        if quoted_point < 0 or cost_point < 0:
            issues.append(
                GenerationBillingAuditService._issue(
                    task, "negative_task_points", "任务报价或实际费用小于0"
                )
            )

        if cost_point > quoted_point:
            issues.append(
                GenerationBillingAuditService._issue(
                    task, "cost_exceeds_quote", "任务实际费用超过用户确认的报价"
                )
            )

        expected_cost_count = 1 if quoted_point > 0 else 0
        if len(cost_transactions) != expected_cost_count:
            issues.append(
                GenerationBillingAuditService._issue(
                    task,
                    "cost_transaction_count_mismatch",
                    f"任务冻结流水数量应为{expected_cost_count}，实际为{len(cost_transactions)}",
                )
            )
        elif (
            cost_transactions
            and int(cost_transactions[0].change_amount) != -quoted_point
        ):
            issues.append(
                GenerationBillingAuditService._issue(
                    task,
                    "cost_transaction_amount_mismatch",
                    "任务冻结流水金额与报价积分不一致",
                )
            )

        # Interrupted chats remain failed for result delivery. Manual review
        # uses normal settlement (including a zero-cost adjustment), not a
        # failure refund. Require both a matching receipt and ledger evidence.
        error_code = getattr(task, "error_code", None)
        manual = status == "failed" and error_code in {
            "CHAT_INTERRUPTED_BILLED", "CHAT_INTERRUPTED_REFUNDED"
        }
        if manual:
            snapshot = getattr(task, "pricing_snapshot", None)
            receipt = snapshot.get("settlement_result") if isinstance(snapshot, dict) else None
            metadata = getattr(cost_transactions[0], "metadata", None) if cost_transactions else None
            if not (
                isinstance(receipt, dict)
                and receipt.get("cost_source") == "manual_supplier_receipt"
                and isinstance(receipt.get("reconciliation_receipt_id"), str)
                and receipt["reconciliation_receipt_id"].strip()
                and receipt.get("quoted_point") == quoted_point
                and receipt.get("charged_point") == cost_point
                and (error_code == "CHAT_INTERRUPTED_BILLED") == (cost_point > 0)
                and (quoted_point == 0 or (
                    isinstance(metadata, dict)
                    and metadata.get("status") == "settled"
                    and metadata.get("charged_point") == cost_point
                ))
            ):
                issues.append(GenerationBillingAuditService._issue(
                    task, "invalid_chat_settlement", "中断聊天的核账回执与任务或积分流水不一致"
                ))

        if status == "success" or manual:
            expected_adjustment = quoted_point - cost_point
            expected_adjustment_count = 1 if expected_adjustment else 0

            if len(adjustment_transactions) != expected_adjustment_count:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "adjustment_transaction_count_mismatch",
                        "已结算任务的调整流水数量不正确",
                    )
                )
            elif (
                adjustment_transactions
                and int(adjustment_transactions[0].change_amount) != expected_adjustment
            ):
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "adjustment_transaction_amount_mismatch",
                        "已结算任务的调整金额不正确",
                    )
                )

            if refund_transactions:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "unexpected_refund_transaction",
                        "已结算任务不应存在失败或取消退款流水",
                    )
                )

        elif status in GenerationBillingAuditService.REFUNDED_STATUSES:
            expected_refund_count = 1 if quoted_point > 0 else 0

            if cost_point != 0:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "refunded_task_has_cost",
                        "失败或取消任务的实际费用应为0",
                    )
                )

            if len(refund_transactions) != expected_refund_count:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "refund_transaction_count_mismatch",
                        "失败或取消任务的退款流水数量不正确",
                    )
                )
            elif (
                refund_transactions
                and int(refund_transactions[0].change_amount) != quoted_point
            ):
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "refund_transaction_amount_mismatch",
                        "失败或取消任务的退款金额与报价不一致",
                    )
                )

            if adjustment_transactions:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "unexpected_adjustment_transaction",
                        "失败或取消任务不应存在结算调整流水",
                    )
                )

        elif status in GenerationBillingAuditService.ACTIVE_STATUSES:
            if cost_point != 0:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "active_task_has_cost",
                        "未结束任务的实际费用应为0",
                    )
                )

            if adjustment_transactions or refund_transactions:
                issues.append(
                    GenerationBillingAuditService._issue(
                        task,
                        "active_task_has_settlement_transaction",
                        "未结束任务不应存在结算或退款流水",
                    )
                )
        else:
            issues.append(
                GenerationBillingAuditService._issue(
                    task, "unknown_task_status", f"无法审计任务状态：{status}"
                )
            )

        return issues

    @staticmethod
    @consistent_billing_read
    def audit_user(user_id: int, limit: int = 1000) -> dict[str, Any]:
        """只读审计一个用户的积分账户及最近生成任务。"""
        if limit < 1 or limit > 10000:
            raise BusinessException(message="limit必须在1到10000之间", status_code=400)

        point_account = BillingMapper.read_point_account(user_id)
        if not point_account:
            raise BusinessException(message="用户积分账户不存在", status_code=404)

        tasks = GenerationMapper.list_user_tasks_for_billing_audit(
            user_id=user_id, limit=limit
        )
        task_ids = [int(task.id) for task in tasks]
        transactions = BillingMapper.list_generation_point_transactions(
            user_id=user_id, task_ids=task_ids
        )
        transactions_by_task: dict[int, list[Any]] = defaultdict(list)

        for point_transaction in transactions:
            transactions_by_task[int(point_transaction.related_id)].append(
                point_transaction
            )

        issues: list[GenerationBillingIssue] = []
        for task in tasks:
            issues.extend(
                GenerationBillingAuditService.audit_task(
                    task=task,
                    transactions=transactions_by_task[int(task.id)],
                )
            )

        expected_frozen_balance = GenerationMapper.sum_user_active_quoted_points(
            user_id
        )
        if int(point_account.frozen_balance) != expected_frozen_balance:
            issues.append(
                GenerationBillingIssue(
                    code="frozen_balance_mismatch",
                    message=(
                        "账户冻结积分与待处理/处理中任务报价合计不一致："
                        f"账户={point_account.frozen_balance}，"
                        f"任务合计={expected_frozen_balance}"
                    ),
                )
            )

        latest_transaction = BillingMapper.get_latest_point_transaction(user_id)
        if latest_transaction and int(latest_transaction.balance_after) != int(
            point_account.balance
        ):
            issues.append(
                GenerationBillingIssue(
                    code="balance_after_mismatch",
                    message=(
                        "账户可用积分与最后一条流水余额不一致："
                        f"账户={point_account.balance}，"
                        f"流水={latest_transaction.balance_after}"
                    ),
                )
            )

        return {
            "user_id": user_id,
            "checked_task_count": len(tasks),
            "checked_transaction_count": len(transactions),
            "balance": int(point_account.balance),
            "frozen_balance": int(point_account.frozen_balance),
            "expected_frozen_balance": expected_frozen_balance,
            "issue_count": len(issues),
            "issues": [asdict(issue) for issue in issues],
        }
