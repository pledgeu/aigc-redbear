"""Expiring point lots and monthly grants, serialized by the point-account lock.

Existing untagged balances keep their historic validity. New paid credits keep
expiry and refund provenance in ledger metadata; no destructive backfill.
"""

import uuid
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
    add_months,
    period_points,
)


def lot_metadata(points: int, expires_at) -> dict:
    return {"lot_remaining": points, "lot_expires_at": expires_at.isoformat()}


def _lot_amount(lot):
    value = lot.metadata.get("lot_remaining")
    if type(value) is not int or not 0 <= value <= lot.change_amount:
        raise RuntimeError("积分批次余额无效")
    return value


def track_transaction(entry):
    """Called under the existing account lock before a new ledger row is saved."""
    metadata = dict(entry.metadata or {})
    if entry.change_amount < 0:
        remaining = -entry.change_amount
        allocations = []
        lots = PointTransaction.objects.filter(
            user_id=entry.user_id, metadata__lot_remaining__gt=0
        ).order_by("metadata__lot_expires_at", "id")
        for lot in lots:
            if remaining <= 0:
                break
            data = dict(lot.metadata)
            used = min(remaining, _lot_amount(lot))
            data["lot_remaining"] -= used
            lot.metadata = data
            lot.save(update_fields=["metadata"])
            allocations.append({"lot_id": lot.id, "points": used, "returned": 0})
            remaining -= used
        if allocations:
            metadata["point_allocations"] = allocations
            # Expiring lots were frozen first, followed by untagged balance.
            # On a partial settlement release that latter portion first.
            if remaining and entry.related_type == "generate_task":
                metadata["untagged_points"] = remaining
    elif entry.change_amount > 0 and entry.related_type == "generate_task":
        # Refunds and settlement differences return the same lots and expiry.
        remaining = entry.change_amount
        returned: dict[tuple[int, int], int] = {}
        untagged_returned: dict[int, int] = {}
        for refund in PointTransaction.objects.filter(
            user_id=entry.user_id,
            related_type="generate_task",
            related_id=entry.related_id,
            change_amount__gt=0,
        ):
            for allocation in (refund.metadata or {}).get("point_returns", []):
                key = (allocation["cost_id"], allocation["lot_id"])
                returned[key] = returned.get(key, 0) + allocation["points"]
            for allocation in (refund.metadata or {}).get("untagged_returns", []):
                key = allocation["cost_id"]
                untagged_returned[key] = untagged_returned.get(key, 0) + allocation["points"]
        returns = []
        untagged_returns = []
        costs = PointTransaction.objects.filter(
            user_id=entry.user_id,
            related_type="generate_task",
            related_id=entry.related_id,
            change_amount__lt=0,
        ).order_by("-id")
        for cost in costs:
            allocations = (cost.metadata or {}).get("point_allocations", [])
            if getattr(cost, "transaction_type", None) == "task_cost":
                metadata["reservation_id"] = cost.id
            if "untagged_points" in (cost.metadata or {}):
                untagged = cost.metadata["untagged_points"]
                if (type(untagged) is not int or untagged < 0
                        or untagged + sum(a["points"] for a in allocations) != -cost.change_amount
                        or untagged_returned.get(cost.id, 0) > untagged):
                    raise RuntimeError("冻结批次与流水金额不一致")
                amount = min(remaining, untagged - untagged_returned.get(cost.id, 0))
                if amount:
                    untagged_returns.append({"cost_id": cost.id, "points": amount})
                    remaining -= amount
            for allocation in reversed(allocations):
                key = (cost.id, allocation["lot_id"])
                amount = min(remaining, allocation["points"] - returned.get(key, 0))
                if amount <= 0:
                    continue
                lot = PointTransaction.objects.get(
                    id=allocation["lot_id"], user_id=entry.user_id
                )
                lot_data = dict(lot.metadata)
                lot_data["lot_remaining"] = _lot_amount(lot) + amount
                if lot_data["lot_remaining"] > lot.change_amount:
                    raise RuntimeError("退款超过原始积分批次")
                lot.metadata = lot_data
                lot.save(update_fields=["metadata"])
                returns.append({"cost_id": cost.id, "lot_id": lot.id, "points": amount})
                remaining -= amount
            if remaining <= 0:
                break
        if returns:
            metadata["point_returns"] = returns
        if untagged_returns:
            metadata["untagged_returns"] = untagged_returns
    entry.metadata = metadata


def sync_account(account, now=None):
    """Issue only the current month's benefit; expired missed months never accrue."""
    now = now or timezone.now()
    original_balance = account.balance
    orders = Order.objects.filter(
        user_id=account.user_id, status="paid", metadata__benefit_schedule__isnull=False
    )
    for order in orders:
        data = dict(order.metadata or {})
        schedule = dict(data["benefit_schedule"])
        start = datetime.fromisoformat(schedule["starts_at"])
        months = int(schedule["months"])
        if now < start or schedule.get("finished"):
            continue
        issued = set(schedule.get("issued", []))
        if PointTransaction.objects.filter(
            user_id=account.user_id,
            related_type="order",
            related_id=order.id,
            transaction_type="order_grant",
            change_amount__gt=0,
        ).exists():
            issued.add(0)
        issued.update(
            int(kind.rsplit("_", 1)[-1]) - 1
            for kind in PointTransaction.objects.filter(
                user_id=account.user_id,
                related_type="order",
                related_id=order.id,
                transaction_type__startswith="membership_",
            ).values_list("transaction_type", flat=True)
        )
        for index in range(months):
            period_start, period_end = (
                add_months(start, index),
                add_months(start, index + 1),
            )
            if index in issued or now < period_start:
                continue
            issued.add(index)
            if now >= period_end:
                continue
            points = (
                period_points(int(schedule["total_points"]), months, index)
                if "total_points" in schedule
                else int(schedule["monthly_points"])
            )
            account.balance += points
            grant = PointTransaction.objects.create(
                user_id=account.user_id,
                transaction_no=f"MB{uuid.uuid4().hex.upper()}",
                transaction_type=f"membership_{index + 1:02}",
                change_amount=points,
                balance_after=account.balance,
                related_type="order",
                related_id=order.id,
                description=f"{order.subject} 第 {index + 1} 期会员权益",
                metadata={
                    **lot_metadata(points, period_end),
                    "membership": data.get("membership", {}),
                    "period": index + 1,
                },
            )
            from .personal_referral_service import credit_grant_reward

            credit_grant_reward(order, grant)
    lots = PointTransaction.objects.filter(
        user_id=account.user_id, metadata__lot_remaining__gt=0
    )
    for lot in lots:
        data = dict(lot.metadata)
        if datetime.fromisoformat(data["lot_expires_at"]) > now:
            continue
        points = _lot_amount(lot)
        if points > account.balance:
            raise RuntimeError("积分批次与账户余额不一致")
        account.balance -= points
        data["lot_remaining"] = 0
        lot.metadata = data
        lot.save(update_fields=["metadata"])
        PointTransaction.objects.create(
            user_id=account.user_id,
            transaction_no=f"EX{uuid.uuid4().hex.upper()}",
            transaction_type="points_expired",
            change_amount=-points,
            balance_after=account.balance,
            related_type="point_lot",
            related_id=None,
            description="积分权益到期",
            metadata={"lot_id": lot.id},
        )
    if account.balance != original_balance:
        account.save(update_fields=["balance", "updated_at"])
    return account


def refresh_user_points(user_id):
    with transaction.atomic():
        account = (
            UserPointAccount.objects.select_for_update().filter(user_id=user_id).first()
        )
        return sync_account(account) if account else None


def refund_paid_lots(order, account):
    """Refund unspent new-policy grants; consumed benefits require reconciliation."""
    from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
        BusinessException,
    )

    lots = list(
        PointTransaction.objects.filter(
            user_id=order.user_id,
            related_type="order",
            related_id=order.id,
            metadata__lot_remaining__isnull=False,
        )
    )
    # A consumed/frozen grant must not be silently taken from unrelated top-ups.
    if account.user_id != order.user_id or any(
        type(lot.metadata["lot_remaining"]) is not int or lot.change_amount < 0
        or lot.metadata["lot_remaining"] != lot.change_amount for lot in lots
    ):
        raise BusinessException(
            "订单权益已有使用、冻结、到期或与原批次不符，请先完成财务核对", status_code=409
        )
    amount = sum(lot.change_amount for lot in lots)
    if amount > account.balance:
        raise BusinessException("订单可退积分与账户不一致", status_code=409)
    for lot in lots:
        lot.metadata = {**lot.metadata, "lot_remaining": 0}
        lot.save(update_fields=["metadata"])
    account.balance -= amount
    account.save(update_fields=["balance", "updated_at"])
    PointTransaction.objects.create(
        user_id=order.user_id,
        transaction_no=f"RF{uuid.uuid4().hex.upper()}",
        transaction_type="admin_refund",
        change_amount=-amount,
        balance_after=account.balance,
        related_type="order",
        related_id=order.id,
        description=f"订单 {order.order_no} 退回未使用权益",
        metadata={"refunded_lots": [lot.id for lot in lots],
                  "lot_reversals": [{"lot_id": lot.id, "points": lot.change_amount} for lot in lots]},
    )


def refresh_membership_accounts():
    """Periodic maintenance; balance reads also enforce expiry synchronously."""
    from django.db.models import Q

    member_ids = Order.objects.filter(
        status="paid", metadata__benefit_schedule__isnull=False
    ).values("user_id")
    lot_ids = PointTransaction.objects.filter(metadata__lot_remaining__gt=0).values(
        "user_id"
    )
    for user_id in (
        UserPointAccount.objects.filter(
            Q(user_id__in=member_ids) | Q(user_id__in=lot_ids)
        )
        .values_list("user_id", flat=True)
        .iterator(chunk_size=200)
    ):
        refresh_user_points(user_id)
