import hashlib
import json
import re
import secrets
from datetime import timedelta
from decimal import Decimal

from django.db import (
    IntegrityError,
    transaction,
)
from django.utils import timezone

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
    Plan,
)
from applications.hidata_backend.hidata_common_backend.src.model.users_model import (
    User,
)
from applications.hidata_backend.hidata_common_backend.src.schema.orders_schema import (
    OrderCreateSchema,
    OrderDetailResponseSchema,
    OrderListItemSchema,
    OrderPageResponseSchema,
    PaymentResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.redis_util import (
    RedisUtilError,
    redis_util,
)
from .billing_read_snapshot import consistent_billing_read


class OrdersService:
    """
    订单业务层
    """

    ORDER_EXPIRE_MINUTES = 30

    POINTS_PER_YUAN = Decimal("100")

    IDEMPOTENCY_LOCK_TTL_SECONDS = 30

    IDEMPOTENCY_LOCK_NAMESPACE = "idempotency:order:create"

    ORDER_STATUSES = {
        "pending",
        "paid",
        "cancelled",
        "expired",
        "refunded",
    }

    ORDER_TYPES = {
        "plan_purchase",
        "point_recharge",
    }

    @staticmethod
    def _validate_active_user(user_id: int) -> User:
        """
        校验用户存在且状态正常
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
    def _validate_idempotency_key(idempotency_key: str) -> str:
        """
        对Service入口再次校验幂等键。

        Controller虽然已经校验，
        Service仍保留防御性校验，
        避免以后被其他内部入口绕过。
        """
        idempotency_key = idempotency_key.strip()

        if not re.fullmatch(
            (
                r"[A-Za-z0-9]"
                r"[A-Za-z0-9._:-]{7,127}"
            ),
            idempotency_key,
        ):
            raise BusinessException(
                message="Idempotency-Key格式不正确", status_code=400
            )

        return idempotency_key

    @staticmethod
    def _generate_order_no() -> str:
        """
        生成平台订单编号
        """
        return "ODHS" + secrets.token_hex(15).upper()

    @staticmethod
    def _build_request_hash(request: OrderCreateSchema) -> str:
        """
        构建创建订单请求摘要
        """
        request_data = request.model_dump(mode="json")
        if request_data.get("coupon_id") is None:
            request_data.pop("coupon_id", None)
        # Preserve hashes for standard recharge drafts created before packages existed.
        if request_data.get("recharge_package") == "standard":
            request_data.pop("recharge_package")

        serialized_request = json.dumps(
            request_data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )

        return hashlib.sha256(serialized_request.encode("utf-8")).hexdigest()

    @staticmethod
    def _build_idempotency_lock_key(user_id: int, idempotency_key: str) -> str:
        """
        构建创建订单分布式锁Key
        """
        key_digest = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()

        return f"{OrdersService.IDEMPOTENCY_LOCK_NAMESPACE}:{user_id}:{key_digest}"

    @staticmethod
    def _build_product_snapshot(plan: Plan) -> dict:
        """
        构建不可变套餐快照
        """
        return {
            "plan_id": plan.id,
            "code": plan.code,
            "name": plan.name,
            "description": (plan.description),
            "monthly_points": (plan.monthly_points),
            "price_amount": str(plan.price_amount),
            "currency": plan.currency,
            "max_concurrent_tasks": (plan.max_concurrent_tasks),
            "max_tasks_per_day": (plan.max_tasks_per_day),
            "features": dict(plan.features or {}),
        }

    @staticmethod
    def _build_payment_response(payment: Payment) -> PaymentResponseSchema:
        """
        组装支付公开响应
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
    def _build_order_list_item(order: Order) -> OrderListItemSchema:
        """
        组装订单列表项
        """
        payments = [
            OrdersService._build_payment_response(payment)
            for payment in (order.payments.all())
        ]

        return OrderListItemSchema(
            id=order.id,
            order_no=order.order_no,
            order_type=order.order_type,
            subject=order.subject,
            plan_id=order.plan_id,
            grant_points=order.grant_points,
            amount=order.amount,
            currency=order.currency,
            status=order.status,
            expired_at=order.expired_at,
            paid_at=order.paid_at,
            cancelled_at=order.cancelled_at,
            refunded_at=order.refunded_at,
            created_at=order.created_at,
            updated_at=order.updated_at,
            payments=payments,
        )

    @staticmethod
    def _build_order_detail(order: Order) -> OrderDetailResponseSchema:
        """
        组装订单详情
        """
        payments = [
            OrdersService._build_payment_response(payment)
            for payment in (order.payments.all())
        ]

        return OrderDetailResponseSchema(
            id=order.id,
            order_no=order.order_no,
            order_type=order.order_type,
            subject=order.subject,
            plan_id=order.plan_id,
            grant_points=order.grant_points,
            amount=order.amount,
            currency=order.currency,
            status=order.status,
            product_snapshot=(order.product_snapshot or {}),
            expired_at=order.expired_at,
            paid_at=order.paid_at,
            cancelled_at=order.cancelled_at,
            refunded_at=order.refunded_at,
            created_at=order.created_at,
            updated_at=order.updated_at,
            payments=payments,
        )

    @staticmethod
    def _get_idempotent_order_response(
        user_id: int, idempotency_key: str, request_hash: str
    ) -> OrderDetailResponseSchema | None:
        """
        查询并校验已经存在的幂等订单
        """
        existing_order = OrdersMapper.get_user_order_by_idempotency_key(
            user_id=user_id, idempotency_key=(idempotency_key)
        )

        if not existing_order:
            return None

        if existing_order.request_hash != request_hash:
            raise BusinessException(
                message=("当前Idempotency-Key已被其他订单请求使用"), status_code=409
            )

        return OrdersService._build_order_detail(existing_order)

    @staticmethod
    def create_order(
        user_id: int, request: OrderCreateSchema, idempotency_key: str
    ) -> OrderDetailResponseSchema:
        """
        幂等创建套餐购买订单
        """
        user = OrdersService._validate_active_user(user_id)

        idempotency_key = OrdersService._validate_idempotency_key(idempotency_key)

        request_hash = OrdersService._build_request_hash(request)

        existing_response = OrdersService._get_idempotent_order_response(
            user_id=user_id,
            idempotency_key=(idempotency_key),
            request_hash=request_hash,
        )

        if existing_response is not None:
            return existing_response

        lock_key = OrdersService._build_idempotency_lock_key(
            user_id=user_id, idempotency_key=(idempotency_key)
        )

        lock_token: str | None = None
        redis_available = True

        try:
            try:
                lock_token = redis_util.acquire_lock(
                    key=lock_key,
                    ttl_seconds=(OrdersService.IDEMPOTENCY_LOCK_TTL_SECONDS),
                )

            except RedisUtilError:
                # Redis不可用时继续执行，
                # 数据库唯一约束最终兜底。
                redis_available = False

            if redis_available and lock_token is None:
                existing_response = OrdersService._get_idempotent_order_response(
                    user_id=user_id,
                    idempotency_key=(idempotency_key),
                    request_hash=request_hash,
                )

                if existing_response is not None:
                    return existing_response

                raise BusinessException(
                    message=("相同的订单请求正在处理中，请稍后使用相同幂等键重试"),
                    status_code=409,
                )

            existing_response = OrdersService._get_idempotent_order_response(
                user_id=user_id,
                idempotency_key=(idempotency_key),
                request_hash=request_hash,
            )

            if existing_response is not None:
                return existing_response

            try:
                return OrdersService._create_new_order(
                    user=user,
                    request=request,
                    idempotency_key=(idempotency_key),
                    request_hash=request_hash,
                )

            except IntegrityError:
                existing_response = OrdersService._get_idempotent_order_response(
                    user_id=user_id,
                    idempotency_key=(idempotency_key),
                    request_hash=request_hash,
                )

                if existing_response is not None:
                    return existing_response

                raise

        finally:
            if lock_token:
                try:
                    redis_util.release_lock(key=lock_key, token=lock_token)

                except RedisUtilError:
                    # 分布式锁带TTL，
                    # 释放失败不会形成永久死锁。
                    pass

    @staticmethod
    def _create_new_order(
        user: User, request: OrderCreateSchema, idempotency_key: str, request_hash: str
    ) -> OrderDetailResponseSchema:
        """
        根据后台套餐配置创建订单
        """
        from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
            membership_for_user,
        )

        membership = membership_for_user(user.id)
        if membership["sales_channel"] == "channel":
            raise BusinessException(
                message="渠道账户请通过财务结算登记购买", status_code=422
            )
        if request.order_type == "point_recharge":
            return OrdersService._create_point_recharge_order(
                user=user,
                request=request,
                idempotency_key=idempotency_key,
                request_hash=request_hash,
            )

        return OrdersService._create_plan_purchase_order(
            user=user,
            request=request,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )

    @staticmethod
    def _create_plan_purchase_order(
        user: User, request: OrderCreateSchema, idempotency_key: str, request_hash: str
    ) -> OrderDetailResponseSchema:
        from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
            membership_for_user,
        )

        if not request.plan_code:
            raise BusinessException(message="请选择套餐", status_code=400)

        plan = BillingMapper.get_plan_by_code(request.plan_code)

        if not plan:
            raise BusinessException(message="套餐不存在或已禁用", status_code=404)

        price_amount = Decimal(str(plan.price_amount))

        # Free套餐不通过支付订单购买，
        # 也绝不能通过订单获得积分。
        if plan.code == "free" or price_amount <= 0:
            raise BusinessException(
                message=("当前套餐不支持创建支付订单"), status_code=400
            )

        if plan.monthly_points < 0:
            raise BusinessException(message="套餐积分配置不正确", status_code=500)

        currency = str(plan.currency).strip().upper()

        if not currency:
            raise BusinessException(message="套餐币种配置不正确", status_code=500)

        now = timezone.now()

        order = Order(
            order_no=(OrdersService._generate_order_no()),
            user=user,
            idempotency_key=(idempotency_key),
            request_hash=request_hash,
            order_type="plan_purchase",
            plan=plan,
            subject=plan.name,
            grant_points=(plan.monthly_points),
            amount=price_amount,
            currency=currency,
            status="pending",
            product_snapshot=(OrdersService._build_product_snapshot(plan)),
            expired_at=(now + timedelta(minutes=(OrdersService.ORDER_EXPIRE_MINUTES))),
            metadata={"membership": membership_for_user(user.id)},
        )

        return OrdersService._save_order_with_referral(order)

    @staticmethod
    def _create_point_recharge_order(
        user: User, request: OrderCreateSchema, idempotency_key: str, request_hash: str
    ) -> OrderDetailResponseSchema:
        from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
            membership_for_user,
        )

        if request.recharge_amount is None:
            raise BusinessException(message="请填写充值金额", status_code=400)

        amount = Decimal(str(request.recharge_amount)).quantize(Decimal("0.01"))
        if amount < Decimal("0.01"):
            raise BusinessException(message="充值金额不能小于0.01元", status_code=400)

        is_bonus = request.recharge_package == "bonus"
        multiplier = Decimal("1.2") if is_bonus else Decimal("1")
        base_points = int(amount * OrdersService.POINTS_PER_YUAN)
        grant_points = int(amount * OrdersService.POINTS_PER_YUAN * multiplier)
        if grant_points < 1:
            raise BusinessException(message="充值积分不能小于1", status_code=400)

        now = timezone.now()
        subject = f"{'积分充值享惠' if is_bonus else '积分原价充值'} {grant_points} 积分 · {'3个月' if is_bonus else '2年'}有效"
        order = Order(
            order_no=(OrdersService._generate_order_no()),
            user=user,
            idempotency_key=(idempotency_key),
            request_hash=request_hash,
            order_type="point_recharge",
            plan=None,
            subject=subject,
            grant_points=grant_points,
            amount=amount,
            currency="CNY",
            status="pending",
            product_snapshot={
                "type": "point_recharge",
                "exchange_rate": "1 CNY = 100 credits",
                "recharge_package": request.recharge_package,
                "multiplier": str(multiplier),
                "validity_months": 3 if is_bonus else 24,
                "recharge_amount": str(amount),
                "grant_points": grant_points,
                # Composition uses the pre-coupon package, never a later rate.
                "package_base_points": base_points,
                "package_bonus_points": grant_points - base_points,
            },
            expired_at=(now + timedelta(minutes=(OrdersService.ORDER_EXPIRE_MINUTES))),
            metadata={
                "source": "point_recharge",
                "points_validity": "three_months" if is_bonus else "two_years",
                "membership": membership_for_user(user.id),
            },
        )

        return OrdersService._save_order_with_referral(order, request.coupon_id)

    @staticmethod
    def _save_order_with_referral(order: Order, coupon_id: int | None = None) -> OrderDetailResponseSchema:
        from .personal_referral_service import attach_reward_policy
        from .referral_service import referral_snapshot

        with transaction.atomic():
            from .referral_coupon_service import apply_coupon
            coupon = apply_coupon(order, coupon_id) if coupon_id else None
            attach_reward_policy(order)
            referral = referral_snapshot(order)
            if referral:
                order.metadata = {**order.metadata, "referral": referral}
            order = OrdersMapper.create_order(order)
            if coupon:
                coupon.order = order
                coupon.save(update_fields=["order"])
        return OrdersService._build_order_detail(order)

    @staticmethod
    def list_user_orders(
        user_id: int,
        status: str | None = None,
        order_type: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> OrderPageResponseSchema:
        """
        分页查询当前用户订单
        """
        OrdersService._validate_active_user(user_id)

        if offset < 0:
            raise BusinessException(message="offset不能小于0", status_code=400)

        if limit < 1 or limit > 100:
            raise BusinessException(message="limit必须在1到100之间", status_code=400)

        if status is not None and status not in (OrdersService.ORDER_STATUSES):
            raise BusinessException(message="订单状态不正确", status_code=400)

        if order_type is not None and order_type not in (OrdersService.ORDER_TYPES):
            raise BusinessException(message="订单类型不正确", status_code=400)

        now = timezone.now()

        OrdersMapper.expire_user_pending_orders(user_id=user_id, current_time=now)
        return OrdersService._read_orders(user_id, status, order_type, offset, limit)

    @staticmethod
    @consistent_billing_read
    def _read_orders(user_id, status, order_type, offset, limit):
        # Expiration writes must finish before opening the read-only page snapshot.
        orders = OrdersMapper.list_user_orders(
            user_id=user_id,
            status=status,
            order_type=order_type,
            offset=offset,
            limit=limit,
        )

        total = OrdersMapper.count_user_orders(
            user_id=user_id, status=status, order_type=order_type
        )

        return OrderPageResponseSchema(
            items=[OrdersService._build_order_list_item(order) for order in orders],
            total=total,
            offset=offset,
            limit=limit,
        )

    @staticmethod
    def get_user_order(user_id: int, order_no: str) -> OrderDetailResponseSchema:
        """
        查询当前用户订单详情
        """
        OrdersService._validate_active_user(user_id)

        order_no = order_no.strip()

        if not order_no:
            raise BusinessException(message="订单编号不能为空", status_code=400)

        OrdersMapper.expire_user_pending_orders(
            user_id=user_id, current_time=timezone.now()
        )
        return OrdersService._read_order_detail(user_id, order_no)

    @staticmethod
    @consistent_billing_read
    def _read_order_detail(user_id, order_no):
        order = OrdersMapper.get_user_order_by_order_no(
            user_id=user_id, order_no=order_no
        )

        if not order:
            raise BusinessException(message="订单不存在", status_code=404)

        return OrdersService._build_order_detail(order)

    @staticmethod
    def cancel_order(user_id: int, order_no: str) -> OrderDetailResponseSchema:
        """
        取消当前用户待支付订单
        """
        OrdersService._validate_active_user(user_id)

        order_no = order_no.strip()

        if not order_no:
            raise BusinessException(message="订单编号不能为空", status_code=400)

        now = timezone.now()

        OrdersMapper.expire_user_pending_orders(user_id=user_id, current_time=now)

        existing_order = OrdersMapper.get_user_order_by_order_no(
            user_id=user_id, order_no=order_no
        )

        if not existing_order:
            raise BusinessException(message="订单不存在", status_code=404)

        with transaction.atomic():
            order = OrdersMapper.get_order_for_update(existing_order.id)

            if not order or order.user_id != user_id:
                raise BusinessException(message="订单不存在", status_code=404)

            if order.status in {
                "cancelled",
                "expired",
            }:
                pass

            elif order.status != "pending":
                raise BusinessException(
                    message=("当前订单状态不允许取消"), status_code=409
                )

            else:
                # The provider can still collect until its payment is closed.
                # A local cancellation would make a valid callback uncreditable.
                if OrdersMapper.active_order_payments(order.id).exists():
                    raise BusinessException("支付正在处理中，请先核实支付结果，渠道关单后再取消", 409)
                order.status = "cancelled"
                order.cancelled_at = now

                OrdersMapper.update_order(
                    order=order,
                    update_fields=[
                        "status",
                        "cancelled_at",
                    ],
                )

        refreshed_order = OrdersMapper.get_user_order_by_order_no(
            user_id=user_id, order_no=order_no
        )

        return OrdersService._build_order_detail(refreshed_order)
