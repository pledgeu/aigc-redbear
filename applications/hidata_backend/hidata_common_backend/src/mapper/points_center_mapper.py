"""Read-only, user-scoped queries for the membership and points pages."""

from django.db.models import Q, Sum

from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Payment,
    PointTransaction,
)
from applications.hidata_backend.hidata_common_backend.src.model.generation_model import (
    GenerateTask,
)
from applications.hidata_backend.hidata_common_backend.src.utils.billing_consumption import (
    charged_tasks_filter,
)


class PointsCenterMapper:
    get_user = staticmethod(UserMapper.get_user_by_id)

    @staticmethod
    def get_account(user_id: int):
        from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
            BillingMapper,
        )

        return BillingMapper.get_point_account(user_id)

    @staticmethod
    def _consumption_tasks(user_id: int):
        # Canvas saves are not generation attempts. Keep zero-cost, failed and
        # cancelled generation tasks in the history, just as the admin view does.
        return GenerateTask.objects.filter(user_id=user_id).exclude(
            task_type="workflow_snapshot"
        )

    @staticmethod
    def total_consumed(user_id: int) -> int:
        return (
            PointsCenterMapper._consumption_tasks(user_id)
            .filter(charged_tasks_filter())
            .aggregate(total=Sum("cost_point"))["total"]
            or 0
        )

    @staticmethod
    def consumption(user_id: int, offset: int, limit: int, keyword: str):
        query = PointsCenterMapper._consumption_tasks(user_id)
        if keyword:
            query = query.filter(
                Q(title__icontains=keyword)
                | Q(task_id__icontains=keyword)
                | Q(model__name__icontains=keyword)
            )
        total = query.count()
        page = (
            query.select_related("model")
            .only(
                "task_id", "title", "model__name", "status", "error_code", "cost_point",
                "quoted_point", "created_at", "pricing_snapshot",
            )
            .order_by("-created_at", "-id")[offset : offset + limit]
        )
        return list(page), total

    @staticmethod
    def payment(user_id: int, payment_no: str):
        return (
            Payment.objects.filter(
                user_id=user_id, order__user_id=user_id, payment_no=payment_no
            )
            .select_related("order")
            .first()
        )

    @staticmethod
    def payment_credit(payment: Payment):
        from applications.hidata_backend.hidata_common_backend.src.service.payment_credit import (
            first_credit,
        )

        payments = list(
            Payment.objects.filter(
                user_id=payment.user_id, order_id=payment.order_id, status="success"
            ).only("payment_no", "status")
        )
        entries = list(
            PointTransaction.objects.filter(
                user_id=payment.user_id, related_type="order", related_id=payment.order_id,
                transaction_type__in=("order_grant", "membership_01"),
            ).only("user_id", "related_type", "related_id", "transaction_type", "change_amount", "metadata")
        )
        return first_credit(payment.order, payment, payments, entries)
