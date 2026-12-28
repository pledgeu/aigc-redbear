from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class PointsOverviewSchema(BaseModel):
    balance: int
    frozen_balance: int
    total_consumed: int = Field(ge=0)


class PointsConsumptionSchema(BaseModel):
    task_id: str
    title: str
    model_name: str
    status: str
    cost_point: int
    quoted_point: int
    created_at: datetime
    order_no: str | None = None
    related_type: str | None = None
    related_id: int | None = None


class PointsConsumptionPageSchema(BaseModel):
    items: list[PointsConsumptionSchema]
    total: int
    offset: int
    limit: int


class PointBatchSchema(BaseModel):
    id: int
    kind: Literal["membership", "gift", "group", "other"]
    label: str
    total_points: int
    remaining_points: int
    expires_at: datetime | None = None
    source: str | None = None


class PointBatchPageSchema(BaseModel):
    items: list[PointBatchSchema]
    totals: dict[str, int]


class PaymentSettlementSchema(BaseModel):
    payment_no: str
    order_no: str
    payment_status: str
    order_status: str
    settlement_status: Literal[
        "credited", "scheduled", "pending_credit", "awaiting_payment", "refunded"
    ]
    credited_points: int
    grant_points: int
    balance: int
    amount: Decimal
    channel: str
