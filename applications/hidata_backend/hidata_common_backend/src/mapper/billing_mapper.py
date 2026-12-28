from django.db.models import Q
from django.utils import timezone

from applications.hidata_backend.hidata_common_backend.src.model.billing_model import (
    Plan,
    PointTransaction,
    UserPointAccount,
    UserSubscription,
)


class BillingMapper:
    """
    套餐、订阅和积分数据访问层
    """

    # =========================
    # 套餐
    # =========================

    @staticmethod
    def get_plan_by_code(code: str):
        """
        根据套餐编码查询启用中的套餐
        """
        return Plan.objects.filter(code=code, status=1).first()

    @staticmethod
    def list_active_paid_plans():
        """
        List enabled paid plans for checkout.
        """
        return Plan.objects.filter(status=1, price_amount__gt=0).order_by(
            "price_amount", "id"
        )

    # =========================
    # 用户订阅
    # =========================

    @staticmethod
    def create_subscription(subscription: UserSubscription) -> UserSubscription:
        """
        创建用户套餐订阅
        """
        subscription.save()
        return subscription

    @staticmethod
    def get_active_subscription(user_id: int):
        """
        查询用户当前有效的套餐订阅

        有效条件：
        1. 状态为active
        2. 永不过期，或者过期时间晚于当前时间
        """
        return (
            UserSubscription.objects.select_related("plan")
            .filter(
                Q(expired_at__isnull=True) | Q(expired_at__gt=timezone.now()),
                user_id=user_id,
                status="active",
            )
            .order_by("-started_at")
            .first()
        )

    @staticmethod
    def get_active_subscription_for_update(user_id: int) -> UserSubscription | None:
        """
        查询并锁定用户当前有效订阅。

        必须在transaction.atomic()中调用，
        防止并发支付重复创建或覆盖订阅。
        """
        return (
            UserSubscription.objects.select_for_update(of=("self",))
            .select_related("plan")
            .filter(
                Q(expired_at__isnull=True) | Q(expired_at__gt=(timezone.now())),
                user_id=user_id,
                status="active",
            )
            .order_by("-started_at")
            .first()
        )

    @staticmethod
    def update_subscription(
        subscription: UserSubscription, update_fields: list[str]
    ) -> UserSubscription:
        """
        更新用户订阅指定字段
        """
        fields = list(
            dict.fromkeys(
                [
                    *update_fields,
                    "updated_at",
                ]
            )
        )

        subscription.save(update_fields=fields)

        return subscription

    # =========================
    # 积分账户
    # =========================

    @staticmethod
    def create_point_account(point_account: UserPointAccount) -> UserPointAccount:
        """
        创建用户积分账户
        """
        point_account.save()
        return point_account

    @staticmethod
    def get_point_account(user_id: int):
        """
        根据用户ID查询积分账户
        """
        from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import (
            refresh_user_points,
        )

        return refresh_user_points(user_id)

    @staticmethod
    def get_point_account_for_audit(user_id: int) -> UserPointAccount | None:
        """仅核对已入账余额，不触发会员发放、积分到期处理或账户行锁。"""
        return UserPointAccount.objects.filter(user_id=user_id).first()

    # =========================
    # 积分流水
    # =========================

    @staticmethod
    def create_point_transaction(
        point_transaction: PointTransaction,
    ) -> PointTransaction:
        """
        创建积分流水
        """
        from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import (
            track_transaction,
        )

        track_transaction(point_transaction)
        point_transaction.save()
        return point_transaction

    @staticmethod
    def list_point_transactions(user_id: int, offset: int = 0, limit: int = 20):
        """
        分页查询用户积分流水
        """
        return PointTransaction.objects.filter(user_id=user_id).order_by(
            "-created_at", "-id"
        )[offset : offset + limit]

    @staticmethod
    def count_point_transactions(user_id: int) -> int:
        """
        查询用户积分流水总数
        """
        return PointTransaction.objects.filter(user_id=user_id).count()

    @staticmethod
    def list_generation_point_transactions(user_id: int, task_ids: list[int]):
        """只读查询一批生成任务关联的积分流水。"""
        if not task_ids:
            return []

        return list(
            PointTransaction.objects.filter(
                user_id=user_id,
                related_type="generate_task",
                related_id__in=task_ids,
            )
            .only("related_id", "transaction_type", "change_amount")
            .order_by("created_at", "id")
        )

    @staticmethod
    def get_latest_point_transaction(user_id: int):
        """查询用户最后一条积分流水，用于核对当前可用余额。"""
        return (
            PointTransaction.objects.filter(user_id=user_id)
            .order_by("-created_at", "-id")
            .first()
        )

    @staticmethod
    def get_point_account_for_update(user_id: int):
        """
        查询并锁定用户积分账户

        必须在transaction.atomic()事务中调用，
        用于防止并发扣减导致余额超扣。
        """
        account = (
            UserPointAccount.objects.select_for_update().filter(user_id=user_id).first()
        )

        from applications.hidata_backend.hidata_common_backend.src.service.membership_points_service import (
            sync_account,
        )

        return sync_account(account) if account else None

    @staticmethod
    def update_point_account(point_account: UserPointAccount) -> UserPointAccount:
        """
        更新积分账户余额和冻结余额
        """
        point_account.save(
            update_fields=[
                "balance",
                "frozen_balance",
                "updated_at",
            ]
        )

        return point_account

    @staticmethod
    def get_related_point_transaction(
        user_id: int, transaction_type: str, related_type: str, related_id: int
    ):
        """
        查询关联业务的积分流水

        用于任务扣费和退款的幂等判断，
        防止同一任务重复扣费或重复退款。
        """
        return PointTransaction.objects.filter(
            user_id=user_id,
            transaction_type=transaction_type,
            related_type=related_type,
            related_id=related_id,
        ).first()
