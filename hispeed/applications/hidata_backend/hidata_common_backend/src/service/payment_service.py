import secrets
import uuid
from datetime import timedelta

from django.db import (
    IntegrityError,
    transaction,
)
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.config.payment_client import (
    payment_client,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.orders_mapper import (
    OrdersMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Order,
    Payment,
    PointTransaction,
    UserSubscription,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.payment_errors import (
    PaymentClientError,
)
from applications.hidata_backend.hidata_common_backend.src.provider.payment.sandbox_payment import (
    SandboxPaymentProvider,
    SandboxPaymentVerificationError,
)
from applications.hidata_backend.hidata_common_backend.src.schema.orders_schema import (
    PaymentCreateSchema,
    PaymentInitiateResponseSchema,
    PaymentResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentProviderQueryResponseSchema,
    PaymentProviderRequestSchema,
    PaymentSuccessNotificationSchema,
    SandboxPaymentConfirmSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.payment_audit import (
    log_payment_audit_event,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)


class PaymentService:
    """
    支付业务层
    """

    PAYMENT_LOCK_TTL_SECONDS = 60

    DEFAULT_SUBSCRIPTION_DURATION_DAYS = 30

    MAX_SUBSCRIPTION_DURATION_DAYS = 3650

    ACTIVE_PAYMENT_STATUSES = {
        "pending",
        "processing",
    }

    @staticmethod
    def _validate_active_user(user_id: int):
        """
        校验当前用户状态
        """
        user = UserMapper.get_user_by_id(user_id)

        if not user:
            raise BusinessException(message="用户不存在", status_code=404)

        if user.status == 2:
            raise BusinessException(message="账号已被禁用", status_code=403)

        if user.status == 3:
            raise BusinessException(message="用户不存在", status_code=404)

        if user.status != 1:
            raise BusinessException(message="账号状态异常", status_code=403)

        return user

    @staticmethod
    def _normalize_order_no(order_no: str) -> str:
        """
        标准化订单编号
        """
        order_no = (order_no or "").strip()

        if not order_no:
            raise BusinessException(message="订单编号不能为空", status_code=400)

        return order_no

    @staticmethod
    def _normalize_payment_no(payment_no: str) -> str:
        """
        标准化并校验支付编号
        """
        payment_no = (payment_no or "").strip().upper()

        if not payment_no or len(payment_no) > 64:
            raise BusinessException(message="支付编号格式不正确", status_code=400)

        return payment_no

    @staticmethod
    def _generate_payment_no() -> str:
        """
        生成平台支付流水号
        """
        # Separate the two storefronts on merchant statements. Retain the
        # existing PY return-page contract and WeChat's 32-character limit.
        return "PYHS" + secrets.token_hex(14).upper()

    @staticmethod
    def _build_lock_key(user_id: int, order_no: str, channel: str) -> str:
        """
        构建支付发起分布式锁Key
        """
        return f"payment:initiate:{user_id}:{order_no}:{channel}"

    @staticmethod
    def _build_payment_response(payment: Payment) -> PaymentResponseSchema:
        """
        组装支付记录响应
        """
        return PaymentResponseSchema(
            id=payment.id,
            payment_no=payment.payment_no,
            channel=payment.channel,
            amount=payment.amount,
            currency=payment.currency,
            status=payment.status,
            third_party_trade_no=(payment.third_party_trade_no),
            failure_code=payment.failure_code,
            failure_message=(payment.failure_message),
            paid_at=payment.paid_at,
            notified_at=payment.notified_at,
            closed_at=payment.closed_at,
            refunded_at=payment.refunded_at,
            created_at=payment.created_at,
            updated_at=payment.updated_at,
        )

    @staticmethod
    def _get_client_payload(payment: Payment) -> dict:
        """
        从支付扩展数据中读取客户端参数
        """
        metadata = payment.metadata

        if not isinstance(metadata, dict):
            return {}

        client_payload = metadata.get("client_payload")

        if not isinstance(client_payload, dict):
            return {}

        return client_payload

    @staticmethod
    def _build_initiate_response(payment: Payment) -> PaymentInitiateResponseSchema:
        """
        组装发起支付响应
        """
        return PaymentInitiateResponseSchema(
            payment=(PaymentService._build_payment_response(payment)),
            client_payload=(PaymentService._get_client_payload(payment)),
        )

    @staticmethod
    def _build_provider_notify_url(channel: str) -> str | None:
        channel_notify_urls = {
            "alipay": settings.ALIPAY_NOTIFY_URL,
            "wechat_pay": settings.WECHAT_PAY_NOTIFY_URL,
        }
        notify_url = (channel_notify_urls.get(channel) or "").strip()
        if notify_url:
            return notify_url

        public_base_url = (settings.PAYMENT_PUBLIC_BASE_URL or "").strip().rstrip("/")
        if public_base_url:
            return f"{public_base_url}/api/orders/payments/notify/{channel}"

        return None

    @staticmethod
    def _expire_order(order: Order, current_time) -> None:
        """
        将已超时待支付订单更新为过期
        """
        order.status = "expired"

        OrdersMapper.update_order(
            order=order,
            update_fields=[
                "status",
            ],
        )

    @staticmethod
    def _validate_payable_order(order: Order, user_id: int, current_time) -> bool:
        """
        校验订单是否允许发起支付。

        返回True表示订单已过期，
        调用方需要在事务提交后抛出异常。
        """
        if order.user_id != user_id:
            raise BusinessException(message="订单不存在", status_code=404)

        if (
            order.status == "pending"
            and order.expired_at is not None
            and order.expired_at <= current_time
        ):
            PaymentService._expire_order(order=order, current_time=current_time)

            return True

        if order.status == "paid":
            raise BusinessException(message="订单已经支付", status_code=409)

        if order.status == "cancelled":
            raise BusinessException(message="订单已经取消", status_code=409)

        if order.status == "expired":
            raise BusinessException(message="订单已经过期", status_code=409)

        if order.status == "refunded":
            raise BusinessException(message="订单已经退款", status_code=409)

        if order.status != "pending":
            raise BusinessException(message="当前订单状态不允许支付", status_code=409)

        if order.amount <= 0:
            raise BusinessException(message="订单支付金额不正确", status_code=500)

        if not order.expired_at:
            raise BusinessException(message="订单过期时间配置不正确", status_code=500)

        return False

    @staticmethod
    def _create_or_get_payment(user_id: int, order_id: int, channel: str) -> Payment:
        """
        创建或取得当前有效支付尝试
        """
        payment: Payment | None = None
        order_expired = False

        try:
            with transaction.atomic():
                order = OrdersMapper.get_order_for_update(order_id)

                if not order:
                    raise BusinessException(message="订单不存在", status_code=404)

                order_expired = PaymentService._validate_payable_order(
                    order=order, user_id=user_id, current_time=timezone.now()
                )

                if not order_expired:
                    payment = OrdersMapper.get_active_order_payment(
                        order_id=order.id, channel=channel
                    )

                    if not payment:
                        # Both gateways can collect, but this order permits one
                        # success. Serialize the check with creation on the order lock.
                        if OrdersMapper.active_order_payments(order.id).exists():
                            raise BusinessException("原渠道支付尚未关闭，请先核实支付结果", 409)
                        if (order.product_snapshot or {}).get("coupon_id"):
                            from .referral_coupon_service import unsettled_attempts
                            if unsettled_attempts(order.id).exists():
                                raise BusinessException("用券订单已有支付单，请先核实原支付单状态", 409)
                        payment = Payment(
                            payment_no=(PaymentService._generate_payment_no()),
                            order=order,
                            user_id=user_id,
                            channel=channel,
                            amount=order.amount,
                            currency=order.currency,
                            status="pending",
                            metadata={
                                "order_no": (order.order_no),
                            },
                        )

                        payment = OrdersMapper.create_payment(payment)

        except IntegrityError:
            payment = OrdersMapper.get_active_order_payment(
                order_id=order_id, channel=channel
            )

            if not payment:
                raise

        if order_expired:
            raise BusinessException(message="订单已经过期", status_code=409)

        if not payment:
            raise BusinessException(message="创建支付记录失败", status_code=500)

        return payment

    @staticmethod
    def _mark_payment_failed(
        payment_no: str, error_code: str, error_message: str
    ) -> None:
        """
        标记支付渠道调用失败
        """
        with transaction.atomic():
            payment = OrdersMapper.get_payment_for_update_by_payment_no(payment_no)

            if not payment:
                return

            if payment.status not in PaymentService.ACTIVE_PAYMENT_STATUSES:
                return
            if PaymentService._get_client_payload(payment):
                # A concurrent retry may fail after the other request succeeded.
                return

            metadata = dict(payment.metadata or {})

            metadata["provider_error"] = {
                "code": error_code,
                "message": error_message[:500],
            }

            payment.status = "failed"
            payment.failure_code = error_code[:100]
            payment.failure_message = error_message[:1000]
            payment.metadata = metadata

            OrdersMapper.update_payment(
                payment=payment,
                update_fields=[
                    "status",
                    "failure_code",
                    "failure_message",
                    "metadata",
                ],
            )

    @staticmethod
    def _call_payment_provider(payment: Payment) -> PaymentInitiateResponseSchema:
        """
        调用具体支付渠道并保存支付参数
        """
        order = payment.order
        notify_url = PaymentService._build_provider_notify_url(payment.channel)

        provider_request = PaymentProviderRequestSchema(
            channel=payment.channel,
            payment_no=payment.payment_no,
            order_no=order.order_no,
            subject=order.subject,
            amount=payment.amount,
            currency=payment.currency,
            expired_at=order.expired_at,
            notify_url=notify_url,
            metadata={
                "order_id": order.id,
                "plan_id": order.plan_id,
                "grant_points": (order.grant_points),
            },
        )

        try:
            provider_response = payment_client.create_payment(provider_request)

        except PaymentClientError as exc:
            PaymentService._mark_payment_failed(
                payment_no=payment.payment_no,
                error_code=exc.error_code,
                error_message=exc.message,
            )

            raise BusinessException(
                message=exc.message, status_code=exc.status_code
            ) from exc

        if provider_response.status not in PaymentService.ACTIVE_PAYMENT_STATUSES:
            PaymentService._mark_payment_failed(
                payment_no=payment.payment_no,
                error_code=("INVALID_PROVIDER_STATUS"),
                error_message=("支付渠道返回了不正确的支付发起状态"),
            )

            raise BusinessException(message="支付渠道响应状态不正确", status_code=502)

        with transaction.atomic():
            locked_payment = OrdersMapper.get_payment_for_update_by_payment_no(
                payment.payment_no
            )

            if not locked_payment:
                raise BusinessException(message="支付记录不存在", status_code=404)

            if locked_payment.status not in PaymentService.ACTIVE_PAYMENT_STATUSES:
                raise BusinessException(
                    message="当前支付状态已发生变化", status_code=409
                )

            metadata = dict(locked_payment.metadata or {})

            metadata.update(
                {
                    "provider_request_id": (provider_response.provider_request_id),
                    "client_payload": (provider_response.client_payload),
                    "provider_metadata": (provider_response.provider_metadata),
                }
            )

            locked_payment.status = provider_response.status
            locked_payment.third_party_trade_no = provider_response.third_party_trade_no
            locked_payment.failure_code = None
            locked_payment.failure_message = None
            locked_payment.metadata = metadata

            OrdersMapper.update_payment(
                payment=locked_payment,
                update_fields=[
                    "status",
                    "third_party_trade_no",
                    "failure_code",
                    "failure_message",
                    "metadata",
                ],
            )

        return PaymentService._build_initiate_response(locked_payment)

    @staticmethod
    def initiate_payment(
        user_id: int, order_no: str, request: PaymentCreateSchema
    ) -> PaymentInitiateResponseSchema:
        """
        为当前用户订单发起支付
        """
        PaymentService._validate_active_user(user_id)

        order_no = PaymentService._normalize_order_no(order_no)

        channel = request.channel.strip().lower()

        supported_channels = payment_client.get_supported_channels()

        if channel not in supported_channels:
            raise BusinessException(
                message=(f"暂不支持支付渠道：{channel}"), status_code=400
            )

        order = OrdersMapper.get_user_order_by_order_no(
            user_id=user_id, order_no=order_no
        )

        if not order:
            raise BusinessException(message="订单不存在", status_code=404)

        lock_key = PaymentService._build_lock_key(
            user_id=user_id, order_no=order_no, channel=channel
        )

        lock_token: str | None = None
        redis_available = True

        try:
            try:
                lock_token = redis_util.acquire_lock(
                    key=lock_key, ttl_seconds=(PaymentService.PAYMENT_LOCK_TTL_SECONDS)
                )

            except RedisUtilError:
                redis_available = False

            if redis_available and lock_token is None:
                active_payment = OrdersMapper.get_active_order_payment(
                    order_id=order.id, channel=channel
                )

                if active_payment:
                    current = active_payment.order
                    if (
                        current.user_id != user_id
                        or current.status != "pending"
                        or not current.expired_at
                        or current.expired_at <= timezone.now()
                    ):
                        raise BusinessException("当前订单已不可支付，请刷新订单状态", 409)
                    PaymentService._validate_payment_order(active_payment, current)
                    client_payload = PaymentService._get_client_payload(active_payment)

                    if client_payload:
                        return PaymentService._build_initiate_response(active_payment)

                raise BusinessException(
                    message=("支付请求正在处理中，请稍后重试"), status_code=409
                )

            payment = PaymentService._create_or_get_payment(
                user_id=user_id, order_id=order.id, channel=channel
            )

            PaymentService._validate_payment_order(payment, order)
            client_payload = PaymentService._get_client_payload(payment)

            if client_payload:
                return PaymentService._build_initiate_response(payment)

            return PaymentService._call_payment_provider(payment)

        finally:
            if lock_token:
                try:
                    redis_util.release_lock(key=lock_key, token=lock_token)

                except RedisUtilError:
                    pass

    @staticmethod
    def _generate_point_transaction_no() -> str:
        """
        生成积分流水编号
        """
        return "PT" + uuid.uuid4().hex.upper()

    @staticmethod
    def _get_subscription_duration_days(order: Order) -> int:
        """
        从订单快照读取订阅有效天数
        """
        snapshot = order.product_snapshot

        if not isinstance(snapshot, dict):
            snapshot = {}

        features = snapshot.get("features")

        if not isinstance(features, dict):
            features = {}

        duration_value = features.get(
            "duration_days", PaymentService.DEFAULT_SUBSCRIPTION_DURATION_DAYS
        )

        if isinstance(duration_value, bool):
            raise BusinessException(message="套餐有效期配置不正确", status_code=500)

        try:
            duration_days = int(duration_value)

        except (
            TypeError,
            ValueError,
        ) as exc:
            raise BusinessException(
                message="套餐有效期配置不正确", status_code=500
            ) from exc

        if (
            duration_days < 1
            or duration_days > PaymentService.MAX_SUBSCRIPTION_DURATION_DAYS
        ):
            raise BusinessException(message="套餐有效期配置不正确", status_code=500)

        return duration_days

    @staticmethod
    def _validate_payment_order(payment: Payment, order: Order) -> None:
        """Detect a stale or misattributed payment before checkout and settlement."""
        if (
            payment.order_id != order.id
            or payment.user_id != order.user_id
            or payment.amount != order.amount
            or payment.currency.upper() != order.currency.upper()
        ):
            raise BusinessException("支付记录与订单不匹配，请核对账务", 409)

    @staticmethod
    def _validate_success_notification(
        payment: Payment, notification: (PaymentSuccessNotificationSchema)
    ) -> None:
        """
        校验支付成功通知与支付记录是否一致
        """
        if payment.channel != notification.channel:
            raise BusinessException(message="支付渠道不匹配", status_code=409)

        if payment.amount != notification.amount:
            raise BusinessException(message="支付金额不匹配", status_code=409)

        if payment.currency.upper() != notification.currency:
            raise BusinessException(message="支付币种不匹配", status_code=409)

        if (
            payment.third_party_trade_no
            and payment.third_party_trade_no != notification.third_party_trade_no
        ):
            raise BusinessException(message="第三方交易号不匹配", status_code=409)

    @staticmethod
    def _grant_order_points(
        order: Order, payment: Payment, point_account, current_time
    ) -> None:
        """
        根据订单快照发放积分
        """
        if order.grant_points <= 0:
            return

        existing_transaction = BillingMapper.get_related_point_transaction(
            user_id=order.user_id,
            transaction_type=("order_grant"),
            related_type="order",
            related_id=order.id,
        )

        if existing_transaction:
            from .payment_credit import grant_is_complete

            meta = existing_transaction.metadata or {}
            if (
                not isinstance(meta, dict)
                or meta.get("payment_no") != payment.payment_no
                or meta.get("channel", payment.channel) != payment.channel
                or (order.order_type == "point_recharge" and existing_transaction.change_amount != order.grant_points)
                or not grant_is_complete(order, existing_transaction)
            ):
                raise BusinessException("订单已有不匹配的积分流水，请核对账务", 409)
            return

        benefit_schedule = (getattr(order, "metadata", None) or {}).get(
            "benefit_schedule"
        )
        grant_points = order.grant_points
        lot = {}
        from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import (
            lot_metadata,
        )
        from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
            add_months,
        )

        if benefit_schedule:
            from datetime import datetime

            from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
                period_points,
            )

            if "total_points" in benefit_schedule:
                grant_points = period_points(
                    int(benefit_schedule["total_points"]),
                    int(benefit_schedule["months"]),
                    0,
                )
            start = datetime.fromisoformat(benefit_schedule["starts_at"])
            already_issued = PointTransaction.objects.filter(
                user_id=order.user_id,
                related_type="order",
                related_id=order.id,
                transaction_type="membership_01",
            ).exists()
            if (
                start > current_time
                or add_months(start, 1) <= current_time
                or already_issued
            ):
                grant_points = 0
            else:
                lot = lot_metadata(grant_points, add_months(start, 1))
                benefit_schedule["issued"] = [0]
                order.metadata = {
                    **order.metadata,
                    "benefit_schedule": benefit_schedule,
                }
                order.save(update_fields=["metadata", "updated_at"])
        elif (
            order.order_type == "point_recharge"
            and (getattr(order, "metadata", None) or {}).get("points_validity")
            in {"two_years", "three_months"}
        ):
            months = 3 if order.metadata["points_validity"] == "three_months" else 24
            lot = lot_metadata(grant_points, add_months(current_time, months))
            snapshot = getattr(order, "product_snapshot", None) or {}
            if "package_base_points" in snapshot or "package_bonus_points" in snapshot:
                base = snapshot.get("package_base_points")
                bonus = snapshot.get("package_bonus_points")
                if (type(base) is not int or type(bonus) is not int or min(base, bonus) < 0
                        or base + bonus != grant_points or snapshot.get("grant_points") != grant_points):
                    raise BusinessException("充值批次的积分构成与订单不一致，请核对账务", 409)
                lot.update(package_base_points=base, package_bonus_points=bonus)
        point_account.balance += grant_points

        BillingMapper.update_point_account(point_account)

        point_transaction = PointTransaction(
            user_id=order.user_id,
            transaction_no=(PaymentService._generate_point_transaction_no()),
            transaction_type=("order_grant"),
            change_amount=grant_points,
            balance_after=(point_account.balance),
            related_type="order",
            related_id=order.id,
            description=(f"购买{order.subject}发放积分"),
            metadata={
                **lot,
                "membership": (getattr(order, "metadata", None) or {}).get(
                    "membership", {}
                ),
                "scheduled": bool(benefit_schedule),
                "order_no": order.order_no,
                "payment_no": (payment.payment_no),
                "channel": payment.channel,
                "settled_at": (current_time.isoformat()),
            },
        )

        BillingMapper.create_point_transaction(point_transaction)
        from .personal_referral_service import credit_grant_reward

        credit_grant_reward(order, point_transaction)

    @staticmethod
    def _activate_order_subscription(order: Order, payment: Payment, paid_at) -> None:
        """
        创建、升级或续期套餐订阅
        """
        if order.order_type == "point_recharge":
            return

        if order.order_type != "plan_purchase":
            raise BusinessException(message="暂不支持当前订单类型结算", status_code=500)

        if not order.plan_id:
            raise BusinessException(message="订单套餐不存在", status_code=500)

        plan = order.plan

        if not plan:
            raise BusinessException(message="订单套餐不存在", status_code=500)

        duration_days = PaymentService._get_subscription_duration_days(order)

        subscription = BillingMapper.get_active_subscription_for_update(order.user_id)

        from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
            add_months,
        )

        features = (order.product_snapshot or {}).get("features", {})
        months = features.get("duration_months")
        period_start = (
            subscription.expired_at
            if subscription is not None and subscription.plan_id == order.plan_id
            and subscription.expired_at
            and subscription.expired_at > paid_at
            else paid_at
        )
        period_end = (
            add_months(period_start, int(months))
            if months
            else period_start + timedelta(days=duration_days)
        )
        if features.get("points_validity") == "monthly":
            order.metadata = {
                **(getattr(order, "metadata", None) or {}),
                "benefit_schedule": {
                    "starts_at": period_start.isoformat(),
                    "months": int(months or 1),
                    "monthly_points": order.grant_points,
                    "issued": [],
                    "total_points": int(
                        features.get(
                            "total_points", order.grant_points * int(months or 1)
                        )
                    ),
                },
            }
            order.save(update_fields=["metadata", "updated_at"])
        subscription_metadata = {
            "membership_features": features,
            "source": "order_payment",
            "last_order_id": order.id,
            "last_order_no": order.order_no,
            "last_payment_no": (payment.payment_no),
            "duration_days": duration_days,
            "renewed_at": (paid_at.isoformat()),
        }

        if not subscription:
            subscription = UserSubscription(
                user_id=order.user_id,
                plan=plan,
                status="active",
                expired_at=period_end,
                metadata=(subscription_metadata),
            )

            BillingMapper.create_subscription(subscription)

            return

        same_plan = subscription.plan_id == order.plan_id

        if same_plan and subscription.expired_at and subscription.expired_at > paid_at:
            period_start = subscription.expired_at

        else:
            period_start = paid_at

        update_fields = [
            "plan",
            "status",
            "expired_at",
            "metadata",
        ]

        if not same_plan or subscription.expired_at is None:
            subscription.started_at = paid_at
            update_fields.append("started_at")

        old_metadata = dict(subscription.metadata or {})

        old_metadata.update(subscription_metadata)

        subscription.plan = plan
        subscription.status = "active"
        subscription.expired_at = period_end
        subscription.metadata = old_metadata

        BillingMapper.update_subscription(
            subscription=subscription, update_fields=update_fields
        )

    @staticmethod
    def settle_payment_success(
        notification: (PaymentSuccessNotificationSchema),
    ) -> PaymentResponseSchema:
        """
        原子结算支付成功通知。

        同一事务完成：
        - 支付成功；
        - 订单已支付；
        - 订阅生效或续期；
        - 积分发放；
        - 积分流水记录。
        """
        initial_payment = OrdersMapper.get_payment_by_payment_no(
            notification.payment_no
        )

        if not initial_payment:
            raise BusinessException(message="支付记录不存在", status_code=404)

        current_time = timezone.now()

        paid_at = notification.paid_at or current_time

        try:
            with transaction.atomic():
                order = OrdersMapper.get_order_for_update(initial_payment.order_id)

                if not order:
                    raise BusinessException(message="订单不存在", status_code=404)

                payment = OrdersMapper.get_payment_for_update_by_payment_no(
                    notification.payment_no
                )

                if not payment:
                    raise BusinessException(message="支付记录不存在", status_code=404)

                PaymentService._validate_payment_order(payment, order)
                PaymentService._validate_success_notification(
                    payment=payment, notification=notification
                )

                if payment.status == "success":
                    return PaymentService._build_payment_response(payment)

                if payment.status in {
                    "closed",
                    "refunded",
                }:
                    raise BusinessException(
                        message="当前支付状态不能结算", status_code=409
                    )

                if order.status == "paid":
                    raise BusinessException(
                        message="订单已由其他支付完成", status_code=409
                    )

                if order.status in {
                    "cancelled",
                    "refunded",
                }:
                    raise BusinessException(
                        message="当前订单状态不能结算", status_code=409
                    )

                if order.expired_at and paid_at > order.expired_at:
                    raise BusinessException(
                        message="订单过期后完成支付", status_code=409
                    )

                conflicting_payment = OrdersMapper.get_payment_by_channel_trade_no(
                    channel=(notification.channel),
                    third_party_trade_no=(notification.third_party_trade_no),
                )

                if conflicting_payment and conflicting_payment.id != payment.id:
                    raise BusinessException(
                        message="第三方交易号已被使用", status_code=409
                    )

                point_account = BillingMapper.get_point_account_for_update(
                    order.user_id
                )

                if not point_account:
                    raise BusinessException(
                        message="用户积分账户不存在", status_code=500
                    )

                PaymentService._activate_order_subscription(
                    order=order, payment=payment, paid_at=paid_at
                )

                PaymentService._grant_order_points(
                    order=order,
                    payment=payment,
                    point_account=(point_account),
                    current_time=(current_time),
                )

                payment_metadata = dict(payment.metadata or {})

                payment_metadata.update(
                    {
                        "provider_request_id": (notification.provider_request_id),
                        "provider_notification": (notification.provider_metadata),
                        "settled_at": (current_time.isoformat()),
                    }
                )

                payment.status = "success"
                payment.third_party_trade_no = notification.third_party_trade_no
                payment.paid_at = paid_at
                payment.notified_at = current_time
                payment.failure_code = None
                payment.failure_message = None
                payment.metadata = payment_metadata

                OrdersMapper.update_payment(
                    payment=payment,
                    update_fields=[
                        "status",
                        "third_party_trade_no",
                        "paid_at",
                        "notified_at",
                        "failure_code",
                        "failure_message",
                        "metadata",
                    ],
                )

                order.status = "paid"
                order.paid_at = paid_at
                if (order.metadata or {}).get("referral"):
                    from applications.hidata_backend.hidata_common_backend.src.service.referral_service import (
                        record_first_payment_commission,
                    )

                    record_first_payment_commission(order, paid_at)

                OrdersMapper.update_order(
                    order=order,
                    update_fields=[
                        "status",
                        "paid_at",
                    ],
                )

                return PaymentService._build_payment_response(payment)

        except IntegrityError as exc:
            raise BusinessException(
                message="支付结算发生幂等冲突", status_code=409
            ) from exc

    @staticmethod
    def handle_alipay_notification(params: dict) -> PaymentResponseSchema:
        """
        Verify and settle an Alipay asynchronous notification.
        """
        from applications.hidata_backend.hidata_common_backend.src.provider.payment.alipay_payment import (
            AlipayNotificationError,
            AlipayPaymentProvider,
        )

        try:
            provider = AlipayPaymentProvider()
            notification = provider.parse_success_notification(params)

        except (AlipayNotificationError, PaymentClientError, ValueError) as exc:
            log_payment_audit_event(
                "payment.notification.verify_failed",
                channel="alipay",
                level="warning",
                reason=type(exc).__name__,
            )
            raise BusinessException(
                message="支付宝回调验证失败", status_code=400
            ) from exc

        try:
            response = PaymentService.settle_payment_success(notification)
        except BusinessException as exc:
            log_payment_audit_event(
                "payment.notification.settlement_failed",
                channel="alipay",
                level="warning",
                payment_no=notification.payment_no,
                status_code=exc.status_code,
            )
            raise

        log_payment_audit_event(
            "payment.notification.settled",
            channel="alipay",
            payment_no=response.payment_no,
            status=response.status,
        )
        return response

    @staticmethod
    def _record_gateway_query_result(
        payment_no: str, query_response: PaymentProviderQueryResponseSchema
    ) -> PaymentResponseSchema:
        current_time = timezone.now()

        with transaction.atomic():
            payment = OrdersMapper.get_payment_for_update_by_payment_no(payment_no)

            if not payment:
                raise BusinessException(message="支付记录不存在", status_code=404)

            metadata = dict(payment.metadata or {})
            # Polls can return out of order. Never erase verified closure
            # evidence used to release a coupon or overwrite a final settlement.
            if (
                payment.status in {"success", "refunded"}
                or (metadata.get("last_gateway_query") or {}).get("status") == "closed"
            ):
                return PaymentService._build_payment_response(payment)
            metadata["last_gateway_query"] = {
                "channel": query_response.channel,
                "status": query_response.status,
                "third_party_trade_no": query_response.third_party_trade_no,
                "amount": (
                    str(query_response.amount)
                    if query_response.amount is not None
                    else None
                ),
                "currency": query_response.currency,
                "queried_at": current_time.isoformat(),
                "provider_request_id": query_response.provider_request_id,
                "provider_metadata": query_response.provider_metadata,
            }

            update_fields = ["metadata"]
            payment.metadata = metadata

            if (
                query_response.status == "closed"
                and payment.status in PaymentService.ACTIVE_PAYMENT_STATUSES | {"failed"}
            ):
                payment.status = "closed"
                payment.closed_at = current_time
                update_fields.extend(["status", "closed_at"])

            OrdersMapper.update_payment(payment=payment, update_fields=update_fields)

            return PaymentService._build_payment_response(payment)

    @staticmethod
    def sync_alipay_payment(
        user_id: int,
        payment_no: str,
    ) -> PaymentResponseSchema:
        """
        Reconcile a user's Alipay payment through the official trade query API.
        """
        PaymentService._validate_active_user(user_id)

        payment_no = PaymentService._normalize_payment_no(payment_no)
        payment = OrdersMapper.get_user_payment_by_payment_no(
            user_id=user_id,
            payment_no=payment_no,
        )

        if not payment:
            raise BusinessException(message="Payment record not found", status_code=404)

        if payment.channel != "alipay":
            raise BusinessException(
                message="Current payment is not an Alipay payment", status_code=400
            )

        if payment.status == "success":
            return PaymentService._build_payment_response(payment)

        if payment.status in {"refunded"}:
            raise BusinessException(
                message="Current payment status cannot be synchronized",
                status_code=409,
            )

        try:
            query_response = payment_client.query_payment(
                channel="alipay",
                payment_no=payment.payment_no,
            )

        except PaymentClientError as exc:
            raise BusinessException(
                message=exc.message,
                status_code=exc.status_code,
            ) from exc

        if query_response.payment_no != payment.payment_no:
            raise BusinessException(
                message="Alipay query result does not match the payment",
                status_code=502,
            )

        if query_response.status != "success":
            return PaymentService._record_gateway_query_result(
                payment_no=payment.payment_no,
                query_response=query_response,
            )

        if not query_response.third_party_trade_no or query_response.amount is None:
            raise BusinessException(
                message="Alipay successful query result is incomplete",
                status_code=502,
            )

        notification = PaymentSuccessNotificationSchema(
            channel=query_response.channel,
            payment_no=query_response.payment_no,
            third_party_trade_no=query_response.third_party_trade_no,
            amount=query_response.amount,
            currency=query_response.currency,
            paid_at=query_response.paid_at,
            provider_request_id=query_response.provider_request_id,
            provider_metadata={
                **query_response.provider_metadata,
                "source": "alipay_trade_query",
            },
        )

        response = PaymentService.settle_payment_success(notification)
        log_payment_audit_event(
            "payment.gateway_query.settled",
            channel="alipay",
            payment_no=response.payment_no,
            status=response.status,
        )
        return response

    @staticmethod
    def sync_wechat_pay_payment(
        user_id: int,
        payment_no: str,
    ) -> PaymentResponseSchema:
        """
        Reconcile a user's WeChat Pay payment through the official query API.
        """
        PaymentService._validate_active_user(user_id)

        payment_no = PaymentService._normalize_payment_no(payment_no)
        payment = OrdersMapper.get_user_payment_by_payment_no(
            user_id=user_id,
            payment_no=payment_no,
        )

        if not payment:
            raise BusinessException(message="Payment record not found", status_code=404)

        if payment.channel != "wechat_pay":
            raise BusinessException(
                message="Current payment is not a WeChat Pay payment",
                status_code=400,
            )

        if payment.status == "success":
            return PaymentService._build_payment_response(payment)

        if payment.status in {"refunded"}:
            raise BusinessException(
                message="Current payment status cannot be synchronized",
                status_code=409,
            )

        try:
            query_response = payment_client.query_payment(
                channel="wechat_pay",
                payment_no=payment.payment_no,
            )

        except PaymentClientError as exc:
            raise BusinessException(
                message=exc.message,
                status_code=exc.status_code,
            ) from exc

        if query_response.payment_no != payment.payment_no:
            raise BusinessException(
                message="WeChat Pay query result does not match the payment",
                status_code=502,
            )

        if query_response.provider_metadata.get("trade_state") == "REFUND":
            raise BusinessException("微信订单已转入退款，请联系管理员核实", 409)

        if query_response.status != "success":
            return PaymentService._record_gateway_query_result(
                payment_no=payment.payment_no,
                query_response=query_response,
            )

        if not query_response.third_party_trade_no or query_response.amount is None:
            raise BusinessException(
                message="WeChat Pay successful query result is incomplete",
                status_code=502,
            )

        notification = PaymentSuccessNotificationSchema(
            channel=query_response.channel,
            payment_no=query_response.payment_no,
            third_party_trade_no=query_response.third_party_trade_no,
            amount=query_response.amount,
            currency=query_response.currency,
            paid_at=query_response.paid_at,
            provider_request_id=query_response.provider_request_id,
            provider_metadata={
                **query_response.provider_metadata,
                "source": "wechat_pay_transaction_query",
            },
        )

        response = PaymentService.settle_payment_success(notification)
        log_payment_audit_event(
            "payment.gateway_query.settled",
            channel="wechat_pay",
            payment_no=response.payment_no,
            status=response.status,
        )
        return response

    @staticmethod
    def handle_wechat_pay_notification(
        *,
        body: str,
        timestamp: str,
        nonce: str,
        signature: str,
        serial_no: str,
    ) -> PaymentResponseSchema:
        """
        Verify, decrypt, and settle a WeChat Pay API v3 notification.
        """
        from applications.hidata_backend.hidata_common_backend.src.provider.payment.wechat_payment import (
            WechatPayNotificationError,
            WechatPayProvider,
        )

        try:
            provider = WechatPayProvider()
            notification = provider.parse_success_notification(
                body=body,
                timestamp=timestamp,
                nonce=nonce,
                signature=signature,
                serial_no=serial_no,
            )

        except (WechatPayNotificationError, PaymentClientError, ValueError) as exc:
            log_payment_audit_event(
                "payment.notification.verify_failed",
                channel="wechat_pay",
                level="warning",
                reason=type(exc).__name__,
            )
            raise BusinessException(
                message="微信支付回调验证失败", status_code=400
            ) from exc

        try:
            response = PaymentService.settle_payment_success(notification)
        except BusinessException as exc:
            log_payment_audit_event(
                "payment.notification.settlement_failed",
                channel="wechat_pay",
                level="warning",
                payment_no=notification.payment_no,
                status_code=exc.status_code,
            )
            raise

        log_payment_audit_event(
            "payment.notification.settled",
            channel="wechat_pay",
            payment_no=response.payment_no,
            status=response.status,
        )
        return response

    @staticmethod
    def confirm_mock_payment(user_id: int, payment_no: str) -> PaymentResponseSchema:
        """
        Confirm a development mock payment while preserving real settlement rules.
        """
        environment = (settings.APP_ENV or "").strip().lower()
        if environment not in {"local", "development", "test"}:
            raise BusinessException(message="当前环境不允许 mock 支付", status_code=403)
        if not settings.PAYMENT_MOCK_ENABLED:
            raise BusinessException(message="mock 支付未启用", status_code=403)

        payment_no = PaymentService._normalize_payment_no(payment_no)
        payment = OrdersMapper.get_payment_by_payment_no(payment_no)

        if not payment or payment.user_id != user_id:
            raise BusinessException(message="支付记录不存在", status_code=404)
        if payment.channel not in {"alipay", "wechat_pay"}:
            raise BusinessException(
                message="当前支付记录不是 mock 支付", status_code=400
            )

        notification = PaymentSuccessNotificationSchema(
            channel=payment.channel,
            payment_no=payment.payment_no,
            third_party_trade_no=f"MOCK-{payment.channel}-{payment.payment_no}",
            amount=payment.amount,
            currency=payment.currency,
            paid_at=timezone.now(),
            provider_request_id=f"MOCK-NOTIFY-{payment.payment_no}",
            provider_metadata={
                "mock": True,
                "environment": environment,
                "order_no": payment.order.order_no,
            },
        )

        return PaymentService.settle_payment_success(notification)

    @staticmethod
    def confirm_sandbox_payment(
        user_id: int, payment_no: str, request: SandboxPaymentConfirmSchema
    ) -> PaymentResponseSchema:
        """
        确认当前用户的沙箱支付并执行结算。

        仅用于开发和测试环境，
        金额、币种和订单信息全部读取数据库，
        不信任客户端提交的交易数据。
        """
        PaymentService._validate_active_user(user_id)

        payment_no = PaymentService._normalize_payment_no(payment_no)

        payment = OrdersMapper.get_payment_by_payment_no(payment_no)

        if not payment or payment.user_id != user_id:
            raise BusinessException(message="支付记录不存在", status_code=404)

        if payment.channel != "sandbox":
            raise BusinessException(message="当前支付记录不是沙箱支付", status_code=400)

        try:
            sandbox_provider = SandboxPaymentProvider()

            notification = sandbox_provider.create_success_notification(
                payment_no=(payment.payment_no),
                order_no=(payment.order.order_no),
                amount=payment.amount,
                currency=payment.currency,
                sandbox_token=(request.sandbox_token),
            )

        except SandboxPaymentVerificationError as exc:
            raise BusinessException(
                message="沙箱支付Token不正确", status_code=400
            ) from exc

        except RuntimeError as exc:
            raise BusinessException(
                message="当前环境不允许沙箱支付", status_code=403
            ) from exc

        return PaymentService.settle_payment_success(notification)
