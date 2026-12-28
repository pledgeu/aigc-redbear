from applications.hidata_backend.hidata_common_backend.src.mapper.billing_mapper import (
    BillingMapper,
)
from applications.hidata_backend.hidata_common_backend.src.mapper.users_mapper import (
    UserMapper,
)
from applications.hidata_backend.hidata_common_backend.src.schema.billing_schema import (
    PlanResponseSchema,
    PointAccountResponseSchema,
    PointTransactionPageResponseSchema,
    PointTransactionResponseSchema,
    UserSubscriptionResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)


class BillingService:
    """
    用户套餐、订阅和积分业务层
    """

    @staticmethod
    def _build_plan_response(plan) -> PlanResponseSchema:
        from applications.hidata_backend.hidata_common_backend.src.service.membership_service import (
            STORAGE_LIMITS_GB,
        )

        features = dict(plan.features or {})
        features["storage_limit_gb"] = STORAGE_LIMITS_GB.get(features.get("membership_tier"), 5)
        return PlanResponseSchema(
            id=plan.id,
            code=plan.code,
            name=plan.name,
            description=plan.description,
            monthly_points=plan.monthly_points,
            price_amount=plan.price_amount,
            currency=plan.currency,
            max_concurrent_tasks=plan.max_concurrent_tasks,
            max_tasks_per_day=plan.max_tasks_per_day,
            features=features,
            status=plan.status,
        )

    @staticmethod
    def _validate_active_user(user_id: int):
        """
        校验当前用户是否存在且状态正常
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
    def get_current_subscription(user_id: int) -> UserSubscriptionResponseSchema:
        """
        查询当前用户的有效套餐订阅
        """

        # 1. 校验用户
        BillingService._validate_active_user(user_id)

        # 2. 查询有效订阅
        subscription = BillingMapper.get_active_subscription(user_id)

        if not subscription:
            raise BusinessException(message="用户当前没有有效套餐", status_code=404)

        plan = subscription.plan

        # 3. 组装订阅及套餐响应
        return UserSubscriptionResponseSchema(
            id=subscription.id,
            status=subscription.status,
            started_at=subscription.started_at,
            expired_at=subscription.expired_at,
            metadata=subscription.metadata,
            plan=BillingService._build_plan_response(plan),
        )

    @staticmethod
    def list_active_paid_plans() -> list[PlanResponseSchema]:
        """
        List enabled paid plans for checkout.
        """
        return [
            BillingService._build_plan_response(plan)
            for plan in BillingMapper.list_active_paid_plans()
        ]

    @staticmethod
    def get_point_account(user_id: int) -> PointAccountResponseSchema:
        """
        查询当前用户积分账户
        """

        # 1. 校验用户
        BillingService._validate_active_user(user_id)

        # 2. 查询积分账户
        point_account = BillingMapper.get_point_account(user_id)

        if not point_account:
            raise BusinessException(message="用户积分账户不存在", status_code=404)

        # 3. 组装积分账户响应
        return PointAccountResponseSchema(
            id=point_account.id,
            balance=point_account.balance,
            frozen_balance=(point_account.frozen_balance),
            created_at=point_account.created_at,
            updated_at=point_account.updated_at,
        )

    @staticmethod
    def list_point_transactions(
        user_id: int, offset: int = 0, limit: int = 20
    ) -> PointTransactionPageResponseSchema:
        """
        分页查询当前用户积分流水
        """

        # 1. 校验用户
        BillingService._validate_active_user(user_id)

        # 2. 校验分页参数
        if offset < 0:
            raise BusinessException(message="offset不能小于0", status_code=400)

        if limit < 1 or limit > 100:
            raise BusinessException(message="limit必须在1到100之间", status_code=400)

        # 3. 查询积分流水
        transactions = BillingMapper.list_point_transactions(
            user_id=user_id, offset=offset, limit=limit
        )

        total = BillingMapper.count_point_transactions(user_id)

        # 4. 组装积分流水响应
        items = [
            PointTransactionResponseSchema(
                id=item.id,
                transaction_no=item.transaction_no,
                transaction_type=item.transaction_type,
                change_amount=item.change_amount,
                balance_after=item.balance_after,
                related_type=item.related_type,
                related_id=item.related_id,
                description=item.description,
                metadata=item.metadata,
                created_at=item.created_at,
            )
            for item in transactions
        ]

        return PointTransactionPageResponseSchema(
            items=items, total=total, offset=offset, limit=limit
        )
