"""Read-only, user-scoped queries for the membership and points pages."""

from django.db.models import Case, CharField, F, Q, Sum, Value, When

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


class PointsCenterMapper:
    get_user = staticmethod(UserMapper.get_user_by_id)

    @staticmethod
    def get_account(user_id: int):
        from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
            BillingMapper,
        )

        return BillingMapper.get_point_account(user_id)

    @staticmethod
    def total_consumed(user_id: int) -> int:
        return (
            GenerateTask.objects.filter(user_id=user_id, status="success").aggregate(
                total=Sum("cost_point")
            )["total"]
            or 0
        )

    @staticmethod
    def consumption(user_id: int, offset: int, limit: int, keyword: str):
        from ..service.seedance_public import MODEL, NAME, aliases

        # Search the same name we display, so a filter cannot reveal the
        # internal model registration or supplier of a historical task.
        query = GenerateTask.objects.filter(user_id=user_id).annotate(
            customer_model_name=Case(When(model__code__in=aliases(MODEL), then=Value(NAME)),
                                     default=F("model__name"), output_field=CharField()))
        if keyword:
            query = query.filter(
                Q(title__icontains=keyword)
                | Q(task_id__icontains=keyword)
                | Q(customer_model_name__icontains=keyword)
            )
        total = query.count()
        return list(
            query.order_by("-created_at", "-id")[offset : offset + limit]
        ), total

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
    def _payment_grants(
        user_id: int, order_id: int, payment_no: str, transaction_type: str = "order_grant"
    ):
        query = PointTransaction.objects.filter(
            user_id=user_id,
            related_type="order",
            related_id=order_id,
            transaction_type=transaction_type,
        )
        scope = Q(metadata__payment_no=payment_no)
        successes = list(
            Payment.objects.filter(
                user_id=user_id, order_id=order_id, status="success"
            ).values_list("payment_no", flat=True)[:2]
        )
        if successes == [payment_no]:
            scope |= ~Q(metadata__has_key="payment_no")
        return query.filter(scope)

    @staticmethod
    def credited_points(user_id: int, order_id: int, payment_no: str) -> int:
        return (
            PointsCenterMapper._payment_grants(user_id, order_id, payment_no)
            .filter(
                change_amount__gt=0,
            )
            .aggregate(total=Sum("change_amount"))["total"]
            or 0
        )

    @staticmethod
    def scheduled_credit_exists(user_id: int, order_id: int, payment_no: str) -> bool:
        return (
            PointsCenterMapper._payment_grants(user_id, order_id, payment_no)
            .filter(
                change_amount=0,
                metadata__scheduled=True,
            )
            .exists()
        )

    @staticmethod
    def first_installment_exists(user_id: int, order_id: int, payment_no: str, points: int) -> bool:
        # Deferred renewals have a zero order_grant. Only the first period
        # replaces that credit, never sum later periods into the initial grant.
        return PointsCenterMapper._payment_grants(
            user_id, order_id, payment_no, "membership_01"
        ).filter(change_amount=points).exists()
