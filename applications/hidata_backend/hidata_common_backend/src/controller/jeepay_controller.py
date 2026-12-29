"""Minimal merchant routes. The legacy direct, diagnostic and demo routes stay unmounted."""
import re
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, Header, Path, Request
from fastapi.responses import PlainTextResponse

from ..config.django_config import django_db_connection
from ..provider.payment.jeepay import JeepayConfig, JeepayError
from ..schema.orders_schema import OrderCreateSchema, OrderDetailResponseSchema, PaymentCreateSchema, PaymentInitiateResponseSchema
from ..schema.points_center_schema import PaymentSettlementSchema
from ..service import jeepay_service
from ..service.auth_session_service import _client_ip
from ..service.orders_service import OrdersService
from ..utils.exception import BusinessException
from ..utils.jwt_util import get_current_user_id


def _config():
    config = JeepayConfig.load()
    if not config.ready:
        raise BusinessException("在线充值暂未开放", 404)
    return config


jeepay_router = APIRouter(prefix="/api/orders", tags=["积分充值"])


@jeepay_router.get("/payments/config/status", dependencies=[Depends(_config)])
def status():
    return {"provider": "jeepay", "environment": "production", "mock_enabled": False,
            "sandbox_enabled": False, "recharge_only": True, "membership_schedule_supported": False}


@jeepay_router.post("", response_model=OrderDetailResponseSchema, status_code=201, dependencies=[Depends(_config)])
@django_db_connection
def create_order(payload: OrderCreateSchema, user_id: int = Depends(get_current_user_id),
                 key: str = Header(alias="Idempotency-Key", min_length=8, max_length=128)):
    return OrdersService.create_order(user_id, payload, key, jeepay=True)


@jeepay_router.post("/{order_no}/payments", response_model=PaymentInitiateResponseSchema)
@django_db_connection
def initiate_payment(request: Request, payload: PaymentCreateSchema, order_no: str = Path(max_length=64),
                     config: JeepayConfig = Depends(_config), user_id: int = Depends(get_current_user_id)):
    return jeepay_service.initiate(config, user_id, order_no, payload.channel, _client_ip(request))


@jeepay_router.post("/payments/{payment_no}/sync", response_model=PaymentSettlementSchema)
@django_db_connection
def sync_payment(payment_no: str = Path(max_length=64), config: JeepayConfig = Depends(_config),
                 user_id: int = Depends(get_current_user_id)):
    return jeepay_service.sync(config, user_id, payment_no)


async def _form(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/x-www-form-urlencoded":
        return None
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > 16384:
            return None
        buf.extend(chunk)
    if re.search(rb"%(?![0-9a-fA-F]{2})", buf):
        return None
    try:
        items = parse_qsl(buf.decode("utf-8"), keep_blank_values=True, strict_parsing=True,
                          errors="strict", max_num_fields=80)
    except ValueError:
        return None
    params = dict(items)
    return params if len(items) == len(params) else None


@jeepay_router.post("/payments/notify/jeepay", response_class=PlainTextResponse)
@django_db_connection
def notification(config: JeepayConfig = Depends(_config), params: dict | None = Depends(_form)):
    # FastAPI runs this synchronous endpoint, including all Django writes, in its worker pool.
    if not params:
        return PlainTextResponse("fail", 400)
    try:
        jeepay_service.notify(config, params)
    except (BusinessException, JeepayError):
        return PlainTextResponse("fail", 400)
    return PlainTextResponse("success")
