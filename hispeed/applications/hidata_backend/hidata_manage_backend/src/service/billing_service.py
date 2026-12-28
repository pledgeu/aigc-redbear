from __future__ import annotations

import hashlib
import re
from decimal import Decimal
from typing import Any

from django.db import connection, transaction
from django.db.models import Q, Sum
from django.utils import timezone
from applications.hidata_backend.hidata_manage_backend.src.utils.security import AdminIdentity

from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    Payment,
    Plan,
    PointTransaction,
    UserPointAccount,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_manage_backend.src.service.common_service import (
    AdminCommonService,
)


from applications.hidata_backend.hidata_common_backend.src.model.generation_model import GenerateTask


class BillingManageService:
    @staticmethod
    def serialize_plan(plan: Plan) -> dict[str, Any]:
        return {
            "code": plan.code,
            "name": plan.name,
            "description": plan.description or "",
            "points": int(plan.monthly_points or 0),
            "features": plan.features or {},
            "price": float(plan.price_amount or 0),
            "currency": plan.currency,
            "max_concurrent_tasks": plan.max_concurrent_tasks,
            "max_tasks_per_day": plan.max_tasks_per_day,
            "enabled": int(plan.status or 1) == 1,
            "created_at": AdminCommonService.format_time(plan.created_at),
            "updated_at": AdminCommonService.format_time(plan.updated_at),
        }

    @staticmethod
    def list_plans(
        offset: int = 0, limit: int = 20, keyword: str = ""
    ) -> dict[str, Any]:
        qs = Plan.objects.order_by("code")
        kw = (keyword or "").strip()
        if kw:
            qs = qs.filter(Q(code__icontains=kw) | Q(name__icontains=kw))
        total = qs.count()
        return {
            "items": [
                BillingManageService.serialize_plan(p)
                for p in qs[offset : offset + limit]
            ],
            "total": total,
        }

    @staticmethod
    @transaction.atomic
    def save_plan(
        code: str,
        *,
        name: str,
        description: str | None,
        monthly_points: int,
        price_amount: Decimal,
        currency: str,
        max_concurrent_tasks: int,
        max_tasks_per_day: int | None,
        features: dict[str, Any] | None,
    ) -> dict[str, Any]:
        plan = Plan.objects.filter(code=code).first()
        if plan is None:
            plan = Plan(code=code)
        plan.name = name
        if description is not None:
            plan.description = description
        plan.monthly_points = monthly_points
        plan.price_amount = price_amount
        plan.currency = currency
        plan.max_concurrent_tasks = max_concurrent_tasks
        plan.max_tasks_per_day = max_tasks_per_day
        if features is not None:
            plan.features = features
        plan.save()
        return BillingManageService.serialize_plan(plan)

    @staticmethod
    @transaction.atomic
    def toggle_plan(code: str) -> dict[str, Any]:
        plan = Plan.objects.filter(code=code).first()
        if plan is None:
            raise BusinessException("套餐不存在", status_code=404)
        plan.status = 3 if int(plan.status or 1) == 1 else 1
        plan.save()
        return BillingManageService.serialize_plan(plan)

    @staticmethod
    @transaction.atomic
    def delete_plan(code: str) -> None:
        plan = Plan.objects.filter(code=code).first()
        if plan is None:
            raise BusinessException("套餐不存在", status_code=404)
        plan.status = 3
        plan.save()

    # ================= 积分管理 =================

    @staticmethod
    def serialize_point_txn(txn: PointTransaction) -> dict[str, Any]:
        return {
            "id": txn.id,
            "account": txn.user.account,
            "transaction_no": txn.transaction_no,
            "transaction_type": txn.transaction_type,
            "related_type": txn.related_type,
            "related_id": txn.related_id,
            "task_no": getattr(txn, "linked_task_no", "") or (txn.metadata or {}).get("task_no", ""),
            "order_no": getattr(txn, "linked_order_no", "") or (txn.metadata or {}).get("order_no", ""),
            "payment_no": (txn.metadata or {}).get("payment_no", ""),
            "third_party_trade_no": (txn.metadata or {}).get("third_party_trade_no", ""),
            "change": txn.change_amount,
            "balance": txn.balance_after,
            "reason": txn.description or "",
            "operator": (txn.metadata or {}).get("operator"),
            "balance_before": txn.balance_after - txn.change_amount,
            "created_at": AdminCommonService.format_time(txn.created_at),
        }


    @staticmethod
    def list_point_transactions(
        offset: int = 0,
        limit: int = 20,
        keyword: str = "",
    ) -> dict[str, Any]:
        qs = (
            PointTransaction.objects
            .select_related("user")
            .order_by("-created_at", "-id")
        )
        kw = (keyword or "").strip()
        # Successful tasks retain their actual settlement amount. Summing
        # negative ledger entries would also count frozen/retried/refunded
        # charges and administrator deductions as usage.
        consumed_tasks = GenerateTask.objects.filter(status="success").exclude(task_type="workflow_snapshot")
        if kw:
            qs = qs.filter(user__account__icontains=kw)
            consumed_tasks = consumed_tasks.filter(user__account__icontains=kw)
        total = qs.count()
        total_consumed = consumed_tasks.aggregate(total=Sum("cost_point"))["total"] or 0
        page = list(qs[offset: offset + limit])
        task_ids = {t.related_id for t in page if t.related_type == "generate_task" and t.related_id}
        order_ids = {t.related_id for t in page if t.related_type == "order" and t.related_id}
        task_numbers = {(pk, user): number for pk, user, number in
                        GenerateTask.objects.filter(id__in=task_ids).values_list("id", "user_id", "task_id")}
        order_numbers = {(pk, user): number for pk, user, number in
                         Order.objects.filter(id__in=order_ids).values_list("id", "user_id", "order_no")}
        for txn in page:
            txn.linked_task_no = task_numbers.get((txn.related_id, txn.user_id), "") if txn.related_type == "generate_task" else ""
            txn.linked_order_no = order_numbers.get((txn.related_id, txn.user_id), "") if txn.related_type == "order" else ""
        return {
            "items": [BillingManageService.serialize_point_txn(t) for t in page],
            "total": total,
            "summary": {"total_consumed": int(total_consumed), "keyword": kw},
        }


    @staticmethod
    @transaction.atomic
    def adjust_points(
        account: str, change_amount: int, reason: str, *, admin: AdminIdentity,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """Return the original ledger receipt and whether this request replayed it."""
        if change_amount == 0:
            raise BusinessException("调整积分数值不能为 0", status_code=400)
        description = reason or "管理员调整"
        transaction_no = None
        if idempotency_key is not None:
            if not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", idempotency_key):
                raise BusinessException("积分调整请求编号无效", status_code=400)
            digest = hashlib.sha256(f"admin-adjust:{admin.user_id}:{idempotency_key}".encode()).digest()
            transaction_no = "ADJ" + digest[:20].hex()
            # Serialize even the first use of a key, before a ledger row exists.
            # The enclosing transaction includes the audit write and releases the lock.
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_advisory_xact_lock(%s)", [int.from_bytes(digest[:8], "big", signed=True)])
            previous = PointTransaction.objects.select_related("user").filter(transaction_no=transaction_no).first()
            if previous is not None:
                if (previous.transaction_type != "admin_adjust" or previous.user.account != account
                        or previous.change_amount != change_amount or previous.description != description
                        or previous.metadata.get("operator", {}).get("id") != admin.user_id):
                    raise BusinessException("该请求编号已用于其他积分调整，请核对流水", status_code=409)
                return BillingManageService.serialize_point_txn(previous), True
        user = UserMapper.get_user_by_account(account)
        if user is None:
            raise BusinessException("用户不存在", status_code=404)
        pa = BillingMapper.get_point_account_for_update(user.id)
        if pa is None:
            UserPointAccount.objects.get_or_create(user=user)
            pa = BillingMapper.get_point_account_for_update(user.id)
        new_balance = (pa.balance or 0) + change_amount
        if new_balance < 0:
            raise BusinessException("积分调整后余额不足", status_code=400)
        if new_balance > 2**63 - 1:
            raise BusinessException("积分调整后余额超出可用范围", status_code=400)
        pa.balance = new_balance
        BillingMapper.update_point_account(pa)
        txn = PointTransaction(
            user=user,
            transaction_no=transaction_no or f"ADJ{user.id}{timezone.now().strftime('%Y%m%d%H%M%S%f')}",
            transaction_type="admin_adjust",
            change_amount=change_amount,
            balance_after=new_balance,
            related_type="admin",
            related_id=None,
            description=description,
            metadata={"operator": {"id": admin.user_id, "account": admin.account, "username": admin.username}},
        )
        BillingMapper.create_point_transaction(txn)
        return BillingManageService.serialize_point_txn(txn), False

    # ================= 订单管理 =================

    @staticmethod
    def serialize_order(order: Order) -> dict[str, Any]:
        order_id = getattr(order, "id", None)
        payments = []
        payment_rows = []
        transactions = []
        if order_id is not None:
            payment_rows = list(
                Payment.objects.filter(order_id=order_id).order_by("created_at")
            )
            transaction_rows = list(
                PointTransaction.objects.filter(
                    user_id=order.user_id,
                    related_type="order",
                    related_id=order_id,
                ).order_by("-created_at")
            )
            from applications.hidata_backend.hidata_common_backend.src.service.payment_credit import (
                credited_for_payment,
                grant_is_complete,
                matching_grants,
            )

            matched = matching_grants(order, payment_rows, transaction_rows)
            for payment in payment_rows:
                grant = matched.get(payment.payment_no)
                payments.append(
                    {
                        **BillingManageService.serialize_payment(payment),
                        "credited_points": credited_for_payment(
                            order, payment, grant, transaction_rows
                        ),
                        "settlement_status": "refunded" if order.status == "refunded" else (("credited" if grant_is_complete(order, grant) else "pending_credit") if payment.status == "success" else "awaiting_payment"),
                        "payment_credit_complete": payment.status == "success"
                        and grant_is_complete(order, grant),
                    }
                )
            transactions = [
                BillingManageService.serialize_order_point_txn(txn)
                for txn in transaction_rows
            ]
        credited_points = sum(
            max(int(txn["change"] or 0), 0)
            for txn in transactions
            if txn["type"] in {"order_grant", "admin_grant"}
            or txn["type"].startswith("membership_")
        )
        settlement_status = BillingManageService.resolve_order_settlement_status(
            order,
            credited_points,
        )
        return {
            "order_no": order.order_no,
            "account": order.user.account,
            "amount": float(order.amount or 0),
            "status": order.status,
            "points": int(order.grant_points or 0),
            "subject": getattr(order, "subject", "") or "",
            "order_type": getattr(order, "order_type", "") or "",
            "currency": getattr(order, "currency", "CNY") or "CNY",
            "credited_points": credited_points,
            "successful_payments": sum(p.status == "success" for p in payment_rows),
            "paid_amount": str(sum((p.amount for p in payment_rows if p.status == "success"), Decimal("0"))),
            "expected_points": sum(int(((p.metadata or {}).get("benefit_schedule") or {}).get("total_points", order.grant_points)) for p in payment_rows if p.status == "success"),
            "settlement_status": settlement_status,
            "payments": payments,
            "transactions": transactions,
            "created_at": AdminCommonService.format_time(order.created_at),
            "paid_at": AdminCommonService.format_time(order.paid_at),
        }

    @staticmethod
    def serialize_payment(payment: Payment) -> dict[str, Any]:
        metadata = payment.metadata if isinstance(payment.metadata, dict) else {}
        return {
            "payment_no": payment.payment_no,
            "channel": payment.channel,
            "amount": str(payment.amount or 0),
            "currency": payment.currency or "CNY",
            "status": payment.status,
            "third_party_trade_no": payment.third_party_trade_no or "",
            "created_at": AdminCommonService.format_time(payment.created_at),
            "paid_at": AdminCommonService.format_time(payment.paid_at),
            "notified_at": AdminCommonService.format_time(payment.notified_at),
            "failure_code": payment.failure_code or "",
            "failure_message": payment.failure_message or "",
            "last_checked_at": metadata.get("last_checked_at") or "",
            "sync_error": metadata.get("sync_error") or "",
            "settlement_source": metadata.get("settlement_source") or "",
        }

    @staticmethod
    def serialize_order_point_txn(txn: PointTransaction) -> dict[str, Any]:
        return {
            "transaction_no": txn.transaction_no,
            "payment_no": (txn.metadata or {}).get("payment_no", ""),
            "type": txn.transaction_type,
            "change": int(txn.change_amount or 0),
            "balance_after": int(txn.balance_after or 0),
            "created_at": AdminCommonService.format_time(txn.created_at),
        }

    @staticmethod
    def resolve_order_settlement_status(order: Order, credited_points: int) -> str:
        if order.status == "refunded":
            return "refunded"
        if order.status == "paid" and (getattr(order, "metadata", None) or {}).get(
            "benefit_schedule"
        ):
            return "scheduled"
        expected_points = int(order.grant_points or 0)
        if order.status == "paid":
            return (
                "credited"
                if expected_points <= 0 or credited_points >= expected_points
                else "pending_credit"
            )
        return "awaiting_payment"

    @staticmethod
    def list_orders(
        offset: int = 0,
        limit: int = 20,
        keyword: str = "",
        status: str = "",
        channel: str = "",
        settlement: str = "",
    ) -> dict[str, Any]:
        qs = Order.objects.select_related("user").order_by("-created_at")
        kw = (keyword or "").strip()
        if kw:
            # The standalone Django registry uses explicit model labels. Query
            # the forward FK so this also works without a reverse payments join.
            matching_payments = Payment.objects.filter(
                Q(payment_no__icontains=kw) | Q(third_party_trade_no__icontains=kw)
            )
            qs = qs.filter(
                Q(order_no__icontains=kw)
                | Q(user__account__icontains=kw)
                | Q(pk__in=matching_payments.values("order_id"))
            )
        if status:
            qs = qs.filter(status=status)
        if channel:
            qs = qs.filter(pk__in=Payment.objects.filter(channel=channel).values("order_id"))
        all_items = [BillingManageService.serialize_order(o) for o in qs]
        if settlement:
            all_items = [
                item
                for item in all_items
                if item.get("settlement_status") == settlement
            ]
        total = len(all_items)
        items = all_items[offset : offset + limit]
        summary = BillingManageService.build_payment_summary(all_items)
        return {"items": items, "total": total, "summary": summary}

    @staticmethod
    def build_payment_summary(items: list[dict[str, Any]]) -> dict[str, Any]:
        paid_amount = sum(
            Decimal(str(item.get("amount") or 0))
            for item in items
            if item.get("status") == "paid"
        )
        return {
            "orders": len(items),
            "payments": sum(len(item.get("payments") or []) for item in items),
            "paid_amount": f"{paid_amount:.2f}",
            "pending_credit": sum(
                1 for item in items if item.get("settlement_status") == "pending_credit"
            ),
        }

    @staticmethod
    def reconcile_payment(payment_no: str) -> dict[str, Any]:
        payment = (
            Payment.objects.select_related("order")
            .filter(payment_no=payment_no)
            .first()
        )
        if payment is None:
            raise BusinessException("支付流水不存在", status_code=404)
        from applications.hidata_backend.hidata_common_backend.src.service.payment_service import (
            PaymentService,
        )

        if payment.channel == "alipay":
            PaymentService.sync_alipay_payment(payment.user_id, payment.payment_no)
        elif payment.channel == "wechat_pay":
            PaymentService.sync_wechat_pay_payment(payment.user_id, payment.payment_no)
        else:
            raise BusinessException("当前支付渠道不支持主动对账", status_code=422)
        payment.refresh_from_db()
        order = payment.order
        credited_points = sum(
            max(int(txn.change_amount or 0), 0)
            for txn in PointTransaction.objects.filter(
                related_type="order",
                related_id=order.id,
            )
        )
        return {
            "settlement_status": BillingManageService.resolve_order_settlement_status(
                order,
                credited_points,
            ),
            "credited_points": credited_points,
        }

    @staticmethod
    @transaction.atomic
    def refund_order(order_no: str, reason: str | None) -> dict[str, Any]:
        order = (
            Order.objects.select_for_update()
            .select_related("user")
            .filter(order_no=order_no)
            .first()
        )
        if order is None:
            raise BusinessException("订单不存在", status_code=404)
        if order.status == "refunded":
            return BillingManageService.serialize_order(order)  # 幂等
        if order.status != "paid":
            raise BusinessException(
                f"仅已支付订单可退款（当前状态：{order.status}）", status_code=400
            )
        if Payment.objects.filter(order_id=order.id, channel__in=["alipay", "wechat_pay"], status="success").exists():
            raise BusinessException("真实支付需要通过支付渠道原路退款，当前后台尚未接入原路退款", status_code=409)
        now = timezone.now()
        order.status = "refunded"
        from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
            cancel_commission,
        )

        cancel_commission(order)
        order.refunded_at = now
        order.save(update_fields=["status", "refunded_at", "updated_at"])
        # 回滚该订单支付的积分（幂等：同一订单同一业务仅一条退款流水）
        pa = BillingMapper.get_point_account_for_update(order.user_id)
        if pa is None:
            raise BusinessException("用户积分账户不存在，请先核对账务", status_code=409)
        lots = PointTransaction.objects.filter(
            user_id=order.user_id,
            related_type="order",
            related_id=order.id,
            metadata__lot_remaining__isnull=False,
        )
        from applications.hidata_backend.hidata_common_backend.src.service.personal_referral_service import reverse_order_rewards

        reverse_order_rewards(order)
        if lots.exists() or (order.metadata or {}).get("benefit_schedule"):
            from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import (
                refund_paid_lots,
            )

            refund_paid_lots(order, pa)
        else:
            grant = sum(
                int(txn.change_amount)
                for txn in PointTransaction.objects.filter(
                    user_id=order.user_id,
                    related_type="order",
                    related_id=order.id,
                    transaction_type="order_grant",
                )
            )
            if grant < 0 or grant > pa.balance:
                raise BusinessException(
                    "订单权益已有使用或冻结，请先完成财务核对", status_code=409
                )
            if grant:
                pa.balance -= grant
                BillingMapper.update_point_account(pa)
                PointTransaction.objects.create(
                    user_id=order.user_id,
                    transaction_no=f"RF{order_no}{timezone.now().strftime('%Y%m%d%H%M%S%f')}",
                    transaction_type="admin_refund",
                    change_amount=-grant,
                    balance_after=pa.balance,
                    related_type="order",
                    related_id=order.id,
                    description=reason or f"订单 {order_no} 退款回滚积分",
                )
        from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
            UserSubscription,
        )

        UserSubscription.objects.filter(
            user_id=order.user_id, metadata__last_order_id=order.id, status="active"
        ).update(status="cancelled", expired_at=now, updated_at=now)
        return BillingManageService.serialize_order(order)

    # ================= 操作记录 =================
