from datetime import datetime

from django.db.models import Case, F, QuerySet, Value, When
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    Payment,
)


class OrdersMapper:
    """
    订单和支付数据访问层
    """

    # =========================
    # 订单
    # =========================

    @staticmethod
    def create_order(order: Order) -> Order:
        """
        创建订单
        """
        order.save()

        return order

    @staticmethod
    def update_order(order: Order, update_fields: list[str]) -> Order:
        """
        更新订单指定字段
        """
        fields = list(
            dict.fromkeys(
                [
                    *update_fields,
                    "updated_at",
                ]
            )
        )

        order.save(update_fields=fields)

        return order

    @staticmethod
    def get_order_by_id(order_id: int) -> Order | None:
        """
        根据订单ID查询订单。

        仅供服务内部使用。
        """
        return (
            Order.objects.select_related("user", "plan")
            .prefetch_related("payments")
            .filter(id=order_id)
            .first()
        )

    @staticmethod
    def get_order_for_update(order_id: int) -> Order | None:
        """
        查询并锁定订单。

        必须在transaction.atomic()事务中调用。
        只锁定orders表当前记录，
        不连带锁定用户或套餐。
        """
        return Order.objects.select_for_update(of=("self",)).filter(id=order_id).first()

    @staticmethod
    def get_user_order_by_order_no(user_id: int, order_no: str) -> Order | None:
        """
        根据订单编号查询当前用户订单
        """
        return OrdersMapper._build_user_order_queryset(user_id).filter(order_no=order_no).first()

    @staticmethod
    def get_user_order_by_idempotency_key(
        user_id: int, idempotency_key: str
    ) -> Order | None:
        """
        根据用户和幂等键查询订单
        """
        return OrdersMapper._build_user_order_queryset(user_id).filter(idempotency_key=idempotency_key).first()

    @staticmethod
    def _build_user_order_queryset(
        user_id: int, status: str | None = None, order_type: str | None = None,
        as_of: datetime | None = None,
    ) -> QuerySet:
        """
        仅在查询结果中显示超时状态。结算仍按渠道实际付款时间核对截止时间。
        """
        queryset = (
            Order.objects.select_related("plan")
            .prefetch_related("payments")
            .filter(user_id=user_id)
            .annotate(display_status=Case(
                When(status="pending", expired_at__lte=as_of or timezone.now(), then=Value("expired")),
                default=F("status"),
            ))
        )

        if status:
            queryset = queryset.filter(display_status=status)

        if order_type:
            queryset = queryset.filter(order_type=order_type)

        return queryset

    @staticmethod
    def list_user_orders(
        user_id: int,
        status: str | None = None,
        order_type: str | None = None,
        offset: int = 0,
        limit: int = 20,
        as_of: datetime | None = None,
    ):
        """
        分页查询用户订单
        """
        return OrdersMapper._build_user_order_queryset(
            user_id=user_id, status=status, order_type=order_type, as_of=as_of
        ).order_by("-created_at", "-id")[offset : offset + limit]

    @staticmethod
    def count_user_orders(
        user_id: int, status: str | None = None, order_type: str | None = None,
        as_of: datetime | None = None,
    ) -> int:
        """
        查询用户订单总数
        """
        return OrdersMapper._build_user_order_queryset(
            user_id=user_id, status=status, order_type=order_type, as_of=as_of
        ).count()

    @staticmethod
    def expire_user_pending_orders(user_id: int, current_time) -> int:
        """
        将当前用户已经超时的待支付订单
        批量更新为expired。

        QuerySet.update不会触发auto_now，
        因此必须显式更新updated_at。
        """
        return Order.objects.filter(
            user_id=user_id,
            status="pending",
            expired_at__isnull=False,
            expired_at__lte=current_time,
        ).update(status="expired", updated_at=current_time)

    # =========================
    # 支付
    # =========================

    @staticmethod
    def create_payment(payment: Payment) -> Payment:
        """
        创建支付记录
        """
        payment.save()

        return payment

    @staticmethod
    def update_payment(payment: Payment, update_fields: list[str]) -> Payment:
        """
        更新支付记录指定字段
        """
        fields = list(
            dict.fromkeys(
                [
                    *update_fields,
                    "updated_at",
                ]
            )
        )

        payment.save(update_fields=fields)

        return payment

    @staticmethod
    def get_payment_by_id(payment_id: int) -> Payment | None:
        """
        根据支付ID查询支付记录
        """
        return (
            Payment.objects.select_related("order", "user")
            .filter(id=payment_id)
            .first()
        )

    @staticmethod
    def get_payment_by_payment_no(payment_no: str) -> Payment | None:
        """
        根据平台支付编号查询支付记录。

        用于支付渠道同步查询和异步回调。
        """
        return (
            Payment.objects.select_related("order", "user")
            .filter(payment_no=payment_no)
            .first()
        )

    @staticmethod
    def get_payment_for_update_by_payment_no(payment_no: str) -> Payment | None:
        """
        根据平台支付编号查询并锁定支付记录。

        必须在transaction.atomic()事务中调用。
        仅锁定payments表当前记录。
        """
        return (
            Payment.objects.select_for_update(of=("self",))
            .filter(payment_no=payment_no)
            .first()
        )

    @staticmethod
    def get_payment_by_channel_trade_no(
        channel: str, third_party_trade_no: str
    ) -> Payment | None:
        """
        根据支付渠道和第三方交易号查询支付记录。

        用于支付回调幂等校验。
        """
        return (
            Payment.objects.select_related("order", "user")
            .filter(channel=channel, third_party_trade_no=(third_party_trade_no))
            .first()
        )

    @staticmethod
    def list_order_payments(order_id: int):
        """
        查询订单的全部支付尝试
        """
        return Payment.objects.filter(order_id=order_id).order_by("created_at")

    @staticmethod
    def get_active_order_payment(order_id: int, channel: str) -> Payment | None:
        """
        查询订单在指定渠道中的有效支付尝试。

        pending或processing状态的支付记录
        可以被重复发起支付请求继续使用，
        避免重复创建支付流水。
        """
        return (
            Payment.objects.select_related("order", "user")
            .filter(
                order_id=order_id,
                channel=channel,
                status__in=[
                    "pending",
                    "processing",
                ],
            )
            .order_by("-created_at")
            .first()
        )

    @staticmethod
    def get_user_payment_by_payment_no(user_id: int, payment_no: str) -> Payment | None:
        """
        根据支付编号查询当前用户支付记录。

        同时匹配user_id，防止越权访问。
        """
        return (
            Payment.objects.select_related("order")
            .filter(user_id=user_id, payment_no=payment_no)
            .first()
        )
