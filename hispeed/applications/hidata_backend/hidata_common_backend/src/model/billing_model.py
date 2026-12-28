from django.db import models


class Plan(models.Model):
    """
    套餐配置表
    """

    id = models.BigAutoField(primary_key=True)
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    monthly_points = models.BigIntegerField(default=0)
    price_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=10, default="CNY")
    max_concurrent_tasks = models.IntegerField(default=1)
    max_tasks_per_day = models.IntegerField(null=True, blank=True)
    features = models.JSONField(default=dict)
    status = models.SmallIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "plans"


class UserSubscription(models.Model):
    """
    用户套餐订阅表
    """

    id = models.BigAutoField(primary_key=True)
    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="subscriptions",
        on_delete=models.CASCADE,
    )

    plan = models.ForeignKey(
        Plan,
        db_column="plan_id",
        related_name="subscriptions",
        on_delete=models.CASCADE,
    )

    status = models.CharField(max_length=20, default="active")

    started_at = models.DateTimeField(auto_now_add=True)

    expired_at = models.DateTimeField(null=True, blank=True)

    metadata = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "user_subscriptions"


class UserPointAccount(models.Model):
    """
    用户积分账户
    """

    id = models.BigAutoField(primary_key=True)

    user = models.OneToOneField(
        "hidata.User",
        db_column="user_id",
        related_name="point_account",
        on_delete=models.CASCADE,
    )

    balance = models.BigIntegerField(default=0)

    frozen_balance = models.BigIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "user_point_accounts"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(balance__gte=0, frozen_balance__gte=0),
                name="ck_hispeed_wallet_nonnegative",
            ),
        ]


class PointTransaction(models.Model):
    """
    积分流水
    """

    id = models.BigAutoField(primary_key=True)

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="point_transactions",
        on_delete=models.CASCADE,
    )

    transaction_no = models.CharField(max_length=64, unique=True)

    transaction_type = models.CharField(max_length=50)

    change_amount = models.BigIntegerField()

    balance_after = models.BigIntegerField()

    related_type = models.CharField(max_length=50, null=True, blank=True)

    related_id = models.BigIntegerField(null=True, blank=True)

    description = models.TextField(null=True, blank=True)

    metadata = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "hidata"
        db_table = "point_transactions"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "user",
                    "transaction_type",
                    "related_type",
                    "related_id",
                ],
                condition=models.Q(related_id__isnull=False),
                name=("uq_point_transaction_related_business"),
            ),
        ]


class Order(models.Model):
    """
    订单表

    保存用户购买套餐或积分商品时的
    不可变交易快照。
    """

    id = models.BigAutoField(primary_key=True)

    order_no = models.CharField(max_length=64, unique=True)

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="orders",
        on_delete=models.CASCADE,
    )

    # 同一用户创建订单时使用的幂等键。
    idempotency_key = models.CharField(max_length=128, null=True, blank=True)

    # 订单创建请求的SHA-256摘要。
    request_hash = models.CharField(max_length=64, null=True, blank=True)

    # plan_purchase：购买套餐；
    # point_recharge：购买积分；
    # 以后可以继续扩展其他订单类型。
    order_type = models.CharField(max_length=50)

    plan = models.ForeignKey(
        Plan,
        db_column="plan_id",
        null=True,
        blank=True,
        related_name="orders",
        on_delete=models.SET_NULL,
    )

    subject = models.CharField(max_length=200)

    # 支付成功后应发放的积分数量。
    grant_points = models.BigIntegerField(default=0)

    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    currency = models.CharField(max_length=10, default="CNY")

    # pending、paid、cancelled、
    # expired、refunded。
    status = models.CharField(max_length=20, default="pending")

    # 保存下单时的套餐编码、名称、价格、
    # 积分和权益，避免管理后台修改套餐后
    # 影响历史订单。
    product_snapshot = models.JSONField(default=dict)

    expired_at = models.DateTimeField(null=True, blank=True)

    paid_at = models.DateTimeField(null=True, blank=True)

    cancelled_at = models.DateTimeField(null=True, blank=True)

    refunded_at = models.DateTimeField(null=True, blank=True)

    metadata = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "orders"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "user",
                    "idempotency_key",
                ],
                name=("uq_order_user_idempotency_key"),
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gte=0), name="ck_order_amount_non_negative"
            ),
            models.CheckConstraint(
                condition=models.Q(grant_points__gte=0),
                name=("ck_order_grant_points_non_negative"),
            ),
        ]


class Payment(models.Model):
    """
    支付流水表

    一个订单允许创建多次支付尝试，
    但只能有一次成功支付。
    """

    id = models.BigAutoField(primary_key=True)

    payment_no = models.CharField(max_length=64, unique=True)

    order = models.ForeignKey(
        Order, db_column="order_id", related_name="payments", on_delete=models.CASCADE
    )

    user = models.ForeignKey(
        "hidata.User",
        db_column="user_id",
        related_name="payments",
        on_delete=models.CASCADE,
    )

    # alipay、wechat_pay等。
    channel = models.CharField(max_length=50)

    amount = models.DecimalField(max_digits=12, decimal_places=2)

    currency = models.CharField(max_length=10, default="CNY")

    # pending、processing、success、
    # failed、closed、refunded。
    status = models.CharField(max_length=20, default="pending")

    # 支付渠道返回的交易编号。
    third_party_trade_no = models.CharField(max_length=128, null=True, blank=True)

    failure_code = models.CharField(max_length=100, null=True, blank=True)

    failure_message = models.TextField(null=True, blank=True)

    paid_at = models.DateTimeField(null=True, blank=True)

    notified_at = models.DateTimeField(null=True, blank=True)

    closed_at = models.DateTimeField(null=True, blank=True)

    refunded_at = models.DateTimeField(null=True, blank=True)

    metadata = models.JSONField(default=dict)

    created_at = models.DateTimeField(auto_now_add=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = "hidata"
        db_table = "payments"

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "channel",
                    "third_party_trade_no",
                ],
                condition=models.Q(third_party_trade_no__isnull=False),
                name=("uq_payment_channel_third_party_trade_no"),
            ),
            models.UniqueConstraint(
                fields=[
                    "order",
                ],
                condition=models.Q(status="success"),
                name=("uq_payment_order_success"),
            ),
            models.UniqueConstraint(
                fields=[
                    "order",
                    "channel",
                ],
                condition=models.Q(
                    status__in=[
                        "pending",
                        "processing",
                    ]
                ),
                name=("uq_payment_order_channel_active"),
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gte=0),
                name=("ck_payment_amount_non_negative"),
            ),
        ]


class ReferralCoupon(models.Model):
    id = models.BigAutoField(primary_key=True)
    owner = models.ForeignKey("hidata.User", on_delete=models.PROTECT, related_name="+")
    signup = models.ForeignKey("hidata.User", on_delete=models.PROTECT, related_name="+")
    discount = models.DecimalField(max_digits=8, decimal_places=2)
    minimum = models.DecimalField(max_digits=8, decimal_places=2)
    expires_at = models.DateTimeField()
    order = models.OneToOneField(Order, null=True, on_delete=models.PROTECT)

    class Meta:
        app_label = "hidata"
        db_table = "referral_coupons"
        unique_together = [("owner", "signup")]
