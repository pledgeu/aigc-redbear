from django.db import transaction
from fastapi import (
    APIRouter,
    Depends,
    Query,
)

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.schema.billing_schema import (
    PlanResponseSchema,
    PointAccountResponseSchema,
    PointTransactionPageResponseSchema,
    UserSubscriptionResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.schema.points_center_schema import (
    PointBatchPageSchema,
    PointsConsumptionPageSchema,
    PointsOverviewSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_service import (
    BillingService,
)
from applications.hidata_backend.hidata_common_backend.src.service.points_center_service import (
    PointsCenterService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

billing_router = APIRouter(prefix="/api/billing", tags=["hidata_common_backend模块"])


@billing_router.get("/plans", response_model=list[PlanResponseSchema])
@django_db_connection
@consistent_billing_read
def list_active_paid_plans():
    """
    List enabled paid plans for checkout.
    """
    return BillingService.list_active_paid_plans()


@billing_router.get("/subscription", response_model=UserSubscriptionResponseSchema)
@django_db_connection
@consistent_billing_read
def get_current_subscription(user_id: int = Depends(get_current_user_id)):
    """
    查询当前登录用户的有效套餐订阅
    """
    return BillingService.get_current_subscription(user_id)


@billing_router.get("/points", response_model=PointAccountResponseSchema)
@django_db_connection
@transaction.atomic
def get_point_account(user_id: int = Depends(get_current_user_id)):
    """
    查询当前登录用户的积分账户
    """
    return BillingService.get_point_account(user_id)


@billing_router.get(
    "/point-transactions", response_model=PointTransactionPageResponseSchema
)
@django_db_connection
@consistent_billing_read
def list_point_transactions(
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
    limit: int = Query(default=20, ge=1, le=100, description="每页数量"),
    user_id: int = Depends(get_current_user_id),
):
    """
    分页查询当前登录用户的积分流水
    """
    return BillingService.list_point_transactions(
        user_id=user_id, offset=offset, limit=limit
    )


@billing_router.get("/points/overview", response_model=PointsOverviewSchema)
@django_db_connection
@transaction.atomic
def get_points_overview(user_id: int = Depends(get_current_user_id)):
    return PointsCenterService.overview(user_id)


@billing_router.get("/points/consumption", response_model=PointsConsumptionPageSchema)
@django_db_connection
@consistent_billing_read
def list_points_consumption(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    keyword: str = Query(default="", max_length=100),
    user_id: int = Depends(get_current_user_id),
):
    return PointsCenterService.consumption(user_id, offset, limit, keyword)


@billing_router.get("/points/batches", response_model=PointBatchPageSchema)
@django_db_connection
@transaction.atomic
def list_point_batches(user_id: int = Depends(get_current_user_id)):
    return PointsCenterService.batches(user_id)
