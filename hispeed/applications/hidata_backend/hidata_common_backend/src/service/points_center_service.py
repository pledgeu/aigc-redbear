"""Display balances after the locked membership accrual/expiry check; never settle payments."""

from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


def _mapper():
    from applications.hidata_backend.hidata_common_backend.src.mapper.points_center_mapper import (
        PointsCenterMapper,
    )

    return PointsCenterMapper


def settlement_state(
    payment_status: str, order_status: str, credited_points: int, grant_points: int = 1
) -> str:
    if payment_status == "refunded" or order_status == "refunded":
        return "refunded"
    if payment_status == "success":
        return (
            "credited"
            if order_status == "paid" and credited_points >= grant_points
            else "pending_credit"
        )
    return "awaiting_payment"


class PointsCenterService:
    @staticmethod
    def _require_user(user_id: int):
        user = _mapper().get_user(user_id)
        if not user or user.status != 1:
            raise BusinessException(message="账号不可用", status_code=403)

    @staticmethod
    def overview(user_id: int):
        PointsCenterService._require_user(user_id)
        account = _mapper().get_account(user_id)
        if account is None:
            raise BusinessException(message="积分账户不存在", status_code=404)
        return {
            "balance": account.balance,
            "frozen_balance": account.frozen_balance,
            "total_consumed": _mapper().total_consumed(user_id),
        }

    @staticmethod
    def consumption(user_id: int, offset: int, limit: int, keyword: str):
        PointsCenterService._require_user(user_id)
        if offset < 0 or not 1 <= limit <= 100 or len(keyword) > 100:
            raise BusinessException(message="查询参数不正确", status_code=400)
        tasks, total = _mapper().consumption(user_id, offset, limit, keyword.strip())
        return {
            "items": [
                {
                    "task_id": task.task_id,
                    "title": task.title or "未命名创作",
                    "model_name": getattr(task, "customer_model_name", None) or "已下架模型",
                    "status": task.status,
                    "cost_point": task.cost_point if task.status == "success" else 0,
                    "quoted_point": task.quoted_point,
                    "created_at": task.created_at,
                    "order_no": (getattr(task, "pricing_snapshot", None) or {}).get("order_no"),
                    "related_type": "generate_task",
                    "related_id": getattr(task, "id", None),
                }
                for task in tasks
            ],
            "total": total,
            "offset": offset,
            "limit": limit,
        }

    @staticmethod
    def payment_status(user_id: int, payment_no: str):
        PointsCenterService._require_user(user_id)
        account = _mapper().get_account(user_id)
        if account is None:
            raise BusinessException(message="积分账户不存在", status_code=404)
        payment = _mapper().payment(user_id, payment_no)
        if payment is None:
            raise BusinessException(message="支付记录不存在", status_code=404)
        order = payment.order
        # A customer may poll without ever opening the order list. Do not
        # persist expiry here or interfere with a delayed success notification.
        order_status = order.status
        if order_status == "pending" and order.expired_at and order.expired_at <= timezone.now():
            order_status = "expired"
        credited = _mapper().credited_points(user_id, order.id, payment.payment_no)
        state = settlement_state(
            payment.status, order_status, credited, order.grant_points
        )
        schedule = (getattr(order, "metadata", None) or {}).get("benefit_schedule", {})
        if (
            state == "pending_credit"
            and order.status == "paid"
            and schedule
            and _mapper().scheduled_credit_exists(user_id, order.id, payment.payment_no)
        ):
            from datetime import datetime

            if datetime.fromisoformat(schedule["starts_at"]) > timezone.now():
                state = "scheduled"
            elif credited == 0 and _mapper().first_installment_exists(
                user_id, order.id, payment.payment_no, order.grant_points
            ):
                credited = order.grant_points
                state = "credited"
        return {
            "payment_no": payment.payment_no,
            "order_no": order.order_no,
            "payment_status": payment.status,
            "order_status": order_status,
            "settlement_status": state,
            "credited_points": credited if state == "credited" else 0,
            "grant_points": order.grant_points,
            "balance": account.balance,
            "amount": str(payment.amount),
            "channel": payment.channel,
        }

    @staticmethod
    def batches(user_id: int):
        """List unexpired and historical point lots with their source labels."""
        from datetime import datetime

        from django.db.models import Exists, OuterRef

        from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
            Order,
            PointTransaction,
        )

        PointsCenterService._require_user(user_id)
        # Both subscriptions and recharges include the buyer's membership
        # snapshot. Use the original order type even for older recharge lots.
        recharges = Order.objects.filter(
            user_id=user_id, pk=OuterRef("related_id"), order_type="point_recharge"
        )
        lots = PointTransaction.objects.filter(
            user_id=user_id, metadata__lot_remaining__isnull=False
        ).annotate(is_recharge=Exists(recharges)).order_by("metadata__lot_expires_at", "id")
        items = []
        totals = {"membership": 0, "gift": 0, "group": 0, "other": 0}
        for lot in lots:
            data = lot.metadata or {}
            remaining = max(0, int(data.get("lot_remaining", 0)))
            total = max(0, int(lot.change_amount or 0))
            if total <= 0:
                continue
            source = str(data.get("source") or "")
            if source == "group_allocation" or data.get("group_code"):
                kind, label = "group", "班组积分"
            elif lot.related_type == "order" and lot.transaction_type == "order_grant" and lot.is_recharge:
                kind, label = "other", "充值积分"
            elif data.get("membership") or lot.transaction_type.startswith("membership_"):
                kind, label = "membership", "会员积分"
            elif lot.transaction_type in {"register_grant", "referral_reward"} or source == "gift":
                kind, label = "gift", "赠送积分"
            else:
                kind, label = "other", "积分"
            totals[kind] += remaining
            expires_at = data.get("lot_expires_at")
            parsed = None
            if expires_at:
                try:
                    parsed = datetime.fromisoformat(str(expires_at))
                except ValueError:
                    parsed = None
            items.append(
                {
                    "id": lot.id,
                    "kind": kind,
                    "label": label,
                    "total_points": total,
                    "remaining_points": remaining,
                    "expires_at": parsed,
                    "source": source or lot.transaction_type,
                }
            )
        return {"items": items, "totals": totals}
