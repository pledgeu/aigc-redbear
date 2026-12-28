"""Task reservations, final charges and refunds under the caller's atomic transaction."""
import uuid

from ..mapper.billing_mapper import BillingMapper
from ..model.billing_model import PointTransaction
from ..model.generation_model import GenerateTask
from ..utils.exception import BusinessException


def generate_point_transaction_no() -> str:
    """
    生成积分流水编号
    """
    return f"PT{uuid.uuid4().hex.upper()}"

def validate_point_amount(value: int, label: str) -> int:
    # bool and fractional numbers must never reach a BigInteger ledger.
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise RuntimeError(f"{label}必须是非负整数")
    return value

def validate_task_cost(task: GenerateTask, cost_transaction):
    """Bind a reservation to this task before touching the shared frozen total."""
    if cost_transaction is None:
        raise RuntimeError("任务冻结积分流水不存在")
    if cost_transaction.change_amount != -task.quoted_point:
        raise RuntimeError("任务冻结积分流水金额与报价不一致")
    metadata = cost_transaction.metadata or {}
    if not isinstance(metadata, dict):
        raise RuntimeError("任务冻结积分流水状态不正确")
    if metadata.get("quoted_point", task.quoted_point) != task.quoted_point:
        raise RuntimeError("任务冻结积分流水快照与报价不一致")
    state = metadata.get("status", "frozen")
    if state not in {"frozen", "settled", "refunded"}:
        raise RuntimeError("任务冻结积分流水状态不正确")
    return state

def freeze_points(task: GenerateTask):
    """
    扣除可用积分并增加冻结积分

    必须在transaction.atomic()内调用。
    """
    validate_point_amount(task.quoted_point, "任务报价积分")
    if task.quoted_point == 0:
        return

    point_account = BillingMapper.get_point_account_for_update(task.user_id)

    if not point_account:
        raise BusinessException(message="用户积分账户不存在", status_code=404)

    existing_transaction = BillingMapper.get_related_point_transaction(
        user_id=task.user_id,
        transaction_type="task_cost",
        related_type="generate_task",
        related_id=task.id,
    )

    if existing_transaction:
        if validate_task_cost(task, existing_transaction) != "frozen":
            raise RuntimeError("已结算或退款的任务不能再次冻结积分")
        return

    if point_account.balance < task.quoted_point:
        raise BusinessException(message="积分余额不足", status_code=402)

    point_account.balance -= task.quoted_point

    point_account.frozen_balance += task.quoted_point

    BillingMapper.update_point_account(point_account)

    BillingMapper.create_point_transaction(
        PointTransaction(
            user_id=task.user_id,
            transaction_no=(generate_point_transaction_no()),
            transaction_type="task_cost",
            change_amount=-task.quoted_point,
            balance_after=(point_account.balance),
            related_type="generate_task",
            related_id=task.id,
            description="生成任务积分冻结",
            metadata={
                "task_id": task.task_id,
                "status": "frozen",
                "quoted_point": (task.quoted_point),
            },
        )
    )

def settle_points(task: GenerateTask, calculated_point: int) -> int:
    """
    结算任务积分并返回最终实际收取积分

    必须在transaction.atomic()内调用。
    """
    validate_point_amount(calculated_point, "任务结算积分")
    quoted_point = validate_point_amount(task.quoted_point, "任务报价积分")

    policy_data = (task.pricing_snapshot or {}).get("policy", {})

    configured_overage_policy = policy_data.get(
        "settlement_overage_policy", "cap_at_quote"
    )

    if configured_overage_policy not in {
        "cap_at_quote",
        "charge_balance_if_available",
    }:
        raise RuntimeError("任务超额结算策略不正确")

    # 报价和实际费用都是0时无需操作账户。
    if quoted_point == 0 and calculated_point == 0:
        return 0

    # 按报价封顶且未冻结积分时，
    # 平台承担全部超出费用。
    if quoted_point == 0:
        return 0

    point_account = BillingMapper.get_point_account_for_update(task.user_id)

    if not point_account:
        raise RuntimeError("用户积分账户不存在")

    cost_transaction = BillingMapper.get_related_point_transaction(
        user_id=task.user_id,
        transaction_type="task_cost",
        related_type="generate_task",
        related_id=task.id,
    )
    state = validate_task_cost(task, cost_transaction)
    refund_transaction = BillingMapper.get_related_point_transaction(
        user_id=task.user_id,
        transaction_type="task_refund",
        related_type="generate_task",
        related_id=task.id,
    )
    if state == "refunded" or refund_transaction is not None:
        raise RuntimeError("已退款的任务不能结算积分")
    if state == "settled":
        charged_point = validate_point_amount(
            cost_transaction.metadata.get("charged_point"), "已结算任务积分"
        )
        if charged_point > quoted_point:
            raise RuntimeError("已结算任务积分超过报价")
        return charged_point

    if point_account.frozen_balance < quoted_point:
        raise RuntimeError("用户冻结积分不足")

    charged_point = min(calculated_point, quoted_point)

    # 用户确认并提交的是任务报价，因此结算金额不得高于报价。
    # 旧快照中的charge_balance_if_available只保留兼容读取，
    # 不再触发超出页面报价的余额补扣。
    # adjustment_point只可能为非负数，表示退还报价差额。
    adjustment_point = quoted_point - charged_point

    point_account.frozen_balance -= quoted_point

    point_account.balance += adjustment_point

    if point_account.balance < 0:
        raise RuntimeError("用户积分余额不能小于0")

    BillingMapper.update_point_account(point_account)

    if adjustment_point != 0:
        BillingMapper.create_point_transaction(
            PointTransaction(
                user_id=task.user_id,
                transaction_no=(generate_point_transaction_no()),
                transaction_type=("task_adjustment"),
                change_amount=(adjustment_point),
                balance_after=(point_account.balance),
                related_type=("generate_task"),
                related_id=task.id,
                description=(
                    "生成任务结算退回差额"
                    if adjustment_point > 0
                    else "生成任务结算补扣差额"
                ),
                metadata={
                    "task_id": task.task_id,
                    "status": "settled",
                    "quoted_point": (quoted_point),
                    "calculated_point": (calculated_point),
                    "charged_point": (charged_point),
                },
            )
        )

    if cost_transaction:
        metadata = dict(cost_transaction.metadata or {})

        metadata.update(
            {
                "status": "settled",
                "quoted_point": (quoted_point),
                "calculated_point": (calculated_point),
                "charged_point": (charged_point),
                "adjustment_point": (adjustment_point),
                "overage_policy": "cap_at_quote",
                "configured_overage_policy": (configured_overage_policy),
                "applied_overage_policy": "cap_at_quote",
            }
        )

        cost_transaction.metadata = metadata

        cost_transaction.save(
            update_fields=[
                "metadata",
            ]
        )

    return charged_point

def refund_points(task: GenerateTask, description: str):
    """
    任务失败或取消后退回积分

    必须在transaction.atomic()内调用。
    """
    validate_point_amount(task.quoted_point, "任务报价积分")
    if task.quoted_point == 0:
        return

    point_account = BillingMapper.get_point_account_for_update(task.user_id)

    if not point_account:
        raise RuntimeError("用户积分账户不存在")

    cost_transaction = BillingMapper.get_related_point_transaction(
        user_id=task.user_id,
        transaction_type="task_cost",
        related_type="generate_task",
        related_id=task.id,
    )
    state = validate_task_cost(task, cost_transaction)
    if state == "settled":
        raise RuntimeError("已结算的任务不能退还冻结积分")

    existing_refund = BillingMapper.get_related_point_transaction(
        user_id=task.user_id,
        transaction_type="task_refund",
        related_type="generate_task",
        related_id=task.id,
    )

    if existing_refund:
        if state != "refunded" or existing_refund.change_amount != task.quoted_point:
            raise RuntimeError("任务退款流水与冻结流水不一致")
        return
    if state == "refunded":
        raise RuntimeError("任务退款流水不存在")

    if point_account.frozen_balance < task.quoted_point:
        raise RuntimeError("用户冻结积分不足，无法退款")

    point_account.frozen_balance -= task.quoted_point

    point_account.balance += task.quoted_point

    BillingMapper.update_point_account(point_account)

    BillingMapper.create_point_transaction(
        PointTransaction(
            user_id=task.user_id,
            transaction_no=(generate_point_transaction_no()),
            transaction_type="task_refund",
            change_amount=task.quoted_point,
            balance_after=(point_account.balance),
            related_type="generate_task",
            related_id=task.id,
            description=description,
            metadata={
                "task_id": task.task_id,
                "status": "refunded",
                "quoted_point": (task.quoted_point),
            },
        )
    )

    if cost_transaction:
        metadata = dict(cost_transaction.metadata or {})

        metadata["status"] = "refunded"

        cost_transaction.metadata = metadata

        cost_transaction.save(
            update_fields=[
                "metadata",
            ]
        )
