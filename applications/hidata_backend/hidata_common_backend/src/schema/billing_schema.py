from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class PlanResponseSchema(BaseModel):
    """
    套餐信息响应
    """

    id: int

    code: str

    name: str

    description: str | None = None

    monthly_points: int

    price_amount: Decimal

    currency: str

    max_concurrent_tasks: int

    max_tasks_per_day: int | None = None

    features: dict[str, Any]

    status: int

    class Config:
        from_attributes = True


class UserSubscriptionResponseSchema(BaseModel):
    """
    当前用户订阅响应
    """

    id: int

    status: str

    started_at: datetime

    expired_at: datetime | None = None

    metadata: dict[str, Any]

    plan: PlanResponseSchema


class PointAccountResponseSchema(BaseModel):
    """
    用户积分账户响应
    """

    id: int

    balance: int

    frozen_balance: int

    created_at: datetime

    updated_at: datetime

    class Config:
        from_attributes = True


class PointTransactionResponseSchema(BaseModel):
    """
    积分流水响应
    """

    id: int

    transaction_no: str

    transaction_type: str

    change_amount: int

    balance_after: int

    related_type: str | None = None

    related_id: int | None = None

    description: str | None = None

    metadata: dict[str, Any]

    created_at: datetime

    class Config:
        from_attributes = True


class PointTransactionPageResponseSchema(BaseModel):
    """
    积分流水分页响应
    """

    items: list[PointTransactionResponseSchema]

    total: int

    offset: int

    limit: int
