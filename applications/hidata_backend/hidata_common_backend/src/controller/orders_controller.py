from django.db import transaction
from fastapi import (
    APIRouter,
    Depends,
    Header,
    Path,
    Query,
    Request,
    status as http_status,
)
from fastapi.responses import JSONResponse, PlainTextResponse

from applications.hidata_backend.hidata_common_backend.src.config.django_config import (
    django_db_connection,
)
from applications.hidata_backend.hidata_common_backend.src.config.payment_client import (
    get_alipay_preflight_status as build_alipay_preflight_status,
    get_payment_config_status as build_payment_config_status,
    get_payment_safety_status as build_payment_safety_status,
    get_wechat_pay_preflight_status as build_wechat_pay_preflight_status,
)
from applications.hidata_backend.hidata_common_backend.src.config.settings import (
    settings,
)
from applications.hidata_backend.hidata_common_backend.src.schema.orders_schema import (
    OrderCreateSchema,
    OrderDetailResponseSchema,
    OrderPageResponseSchema,
    PaymentCreateSchema,
    PaymentInitiateResponseSchema,
    PaymentResponseSchema,
)
from applications.hidata_backend.hidata_common_backend.src.schema.payment_schema import (
    PaymentAlipayPreflightResponseSchema,
    PaymentCallbackProbeResponseSchema,
    PaymentConfigStatusResponseSchema,
    PaymentSafetyStatusResponseSchema,
    PaymentWechatPayPreflightResponseSchema,
    SandboxPaymentConfirmSchema,
)
from applications.hidata_backend.hidata_common_backend.src.schema.points_center_schema import (
    PaymentSettlementSchema,
)
from applications.hidata_backend.hidata_common_backend.src.service.billing_read_snapshot import (
    consistent_billing_read,
)
from applications.hidata_backend.hidata_common_backend.src.service.orders_service import (
    OrdersService,
)
from applications.hidata_backend.hidata_common_backend.src.service.payment_service import (
    PaymentService,
)
from applications.hidata_backend.hidata_common_backend.src.service.points_center_service import (
    PointsCenterService,
)
from applications.hidata_backend.hidata_common_backend.src.utils.exception import (
    BusinessException,
)
from applications.hidata_backend.hidata_common_backend.src.utils.jwt_util import (
    get_current_user_id,
)

orders_router = APIRouter(prefix="/api/orders", tags=["hidata_common_backend模块"])


@orders_router.get("/payments/channels")
def list_payment_channels():
    from ..provider.payment.jeepay import JeepayConfig
    from ..service.jeepay_service import channels
    return {"items": channels(JeepayConfig.load())}


# Legacy checkout, direct callbacks, sandbox and diagnostics stay unmounted.
checkout_router = APIRouter(prefix="/api/orders", tags=["hidata_common_backend模块"])


@checkout_router.get(
    "/payments/config/status", response_model=PaymentConfigStatusResponseSchema
)
def get_payment_config_status():
    """
    Return public-safe payment configuration readiness.
    """
    return build_payment_config_status()


@checkout_router.get(
    "/payments/safety/status", response_model=PaymentSafetyStatusResponseSchema
)
def get_payment_safety_status():
    """
    Return public-safe payment callback and settlement safety controls.
    """
    return build_payment_safety_status()


@checkout_router.get(
    "/payments/alipay/preflight", response_model=PaymentAlipayPreflightResponseSchema
)
def get_alipay_preflight_status():
    """
    Return public-safe Alipay gateway rollout diagnostics.
    """
    return build_alipay_preflight_status()


@checkout_router.get(
    "/payments/wechat-pay/preflight",
    response_model=PaymentWechatPayPreflightResponseSchema,
)
def get_wechat_pay_preflight_status():
    """
    Return public-safe WeChat Pay Native rollout diagnostics.
    """
    return build_wechat_pay_preflight_status()


@checkout_router.get(
    "/payments/notify/{channel}/probe",
    response_model=PaymentCallbackProbeResponseSchema,
)
def probe_payment_notification_route(
    channel: str = Path(..., min_length=1, max_length=50),
):
    """
    Prove that a configured payment notification URL reaches Common Backend.

    Payment providers will still call POST /payments/notify/{channel}; this
    read-only probe is for deployment routing checks and never settles money.
    """
    normalized_channel = channel.strip().lower()
    notify_urls = {
        "alipay": settings.ALIPAY_NOTIFY_URL,
        "wechat_pay": settings.WECHAT_PAY_NOTIFY_URL,
    }

    if normalized_channel not in notify_urls:
        raise BusinessException(message="Unsupported payment channel", status_code=404)

    callback_path = f"/api/orders/payments/notify/{normalized_channel}"
    return PaymentCallbackProbeResponseSchema(
        channel=normalized_channel,
        environment=settings.APP_ENV,
        reachable=True,
        expected_callback_method="POST",
        callback_path=callback_path,
        configured_notify_url=(notify_urls[normalized_channel] or None),
        message=(
            "Common Backend received this probe. Configure the payment provider "
            f"notify URL to POST signed callbacks to {callback_path}."
        ),
    )


@checkout_router.post("/payments/notify/{channel}")
async def receive_payment_notification(
    request: Request,
    channel: str = Path(..., min_length=1, max_length=50),
):
    """
    Receive payment provider notification.
    """
    normalized_channel = channel.strip().lower()

    if normalized_channel == "alipay":
        form = await request.form()
        params = {key: str(value) for key, value in form.multi_items()}

        try:
            PaymentService.handle_alipay_notification(params)
        except BusinessException:
            return PlainTextResponse(
                "fail", status_code=http_status.HTTP_400_BAD_REQUEST
            )

        return PlainTextResponse("success")

    if normalized_channel == "wechat_pay":
        body = (await request.body()).decode("utf-8")
        timestamp = request.headers.get("Wechatpay-Timestamp", "")
        nonce = request.headers.get("Wechatpay-Nonce", "")
        signature = request.headers.get("Wechatpay-Signature", "")
        serial_no = request.headers.get("Wechatpay-Serial", "")

        try:
            PaymentService.handle_wechat_pay_notification(
                body=body,
                timestamp=timestamp,
                nonce=nonce,
                signature=signature,
                serial_no=serial_no,
            )
        except BusinessException:
            return JSONResponse(
                {"code": "FAIL", "message": "失败"},
                status_code=http_status.HTTP_400_BAD_REQUEST,
            )

        return JSONResponse({"code": "SUCCESS", "message": "成功"})

    await request.body()
    return PlainTextResponse("fail", status_code=http_status.HTTP_501_NOT_IMPLEMENTED)


@checkout_router.post(
    "",
    response_model=OrderDetailResponseSchema,
    status_code=http_status.HTTP_201_CREATED,
)
@django_db_connection
def create_order(
    request: OrderCreateSchema,
    idempotency_key: str = Header(
        ...,
        alias="Idempotency-Key",
        min_length=8,
        max_length=128,
        pattern=(
            r"^[A-Za-z0-9]"
            r"[A-Za-z0-9._:-]*$"
        ),
        description=("创建订单幂等键；同一次下单重试必须使用相同Key"),
    ),
    user_id: int = Depends(get_current_user_id),
):
    """
    创建套餐购买订单。

    订单价格、币种和发放积分全部由
    后端套餐配置决定，前端不能指定。
    """
    return OrdersService.create_order(
        user_id=user_id, request=request, idempotency_key=idempotency_key
    )


@checkout_router.post(
    "/{order_no}/payments", response_model=PaymentInitiateResponseSchema
)
@django_db_connection
def initiate_order_payment(
    request: PaymentCreateSchema,
    order_no: str = Path(..., min_length=1, max_length=64, description="平台订单编号"),
    user_id: int = Depends(get_current_user_id),
):
    """
    为当前用户的待支付订单发起支付。

    同一订单、同一渠道存在有效支付记录时，
    会复用原支付记录和客户端支付参数。
    """
    return PaymentService.initiate_payment(
        user_id=user_id, order_no=order_no, request=request
    )


@checkout_router.post(
    "/payments/{payment_no}/mock/confirm", response_model=PaymentResponseSchema
)
@django_db_connection
def confirm_mock_payment(
    payment_no: str = Path(
        ..., min_length=1, max_length=64, description="平台支付编号"
    ),
    user_id: int = Depends(get_current_user_id),
):
    """
    Confirm a development mock payment.
    """
    return PaymentService.confirm_mock_payment(user_id=user_id, payment_no=payment_no)


@checkout_router.post(
    "/payments/{payment_no}/sandbox/confirm", response_model=PaymentResponseSchema
)
@django_db_connection
def confirm_sandbox_payment(
    request: SandboxPaymentConfirmSchema,
    payment_no: str = Path(
        ..., min_length=1, max_length=64, description="平台支付编号"
    ),
    user_id: int = Depends(get_current_user_id),
):
    """
    确认沙箱支付。

    仅允许开发或测试环境调用，
    用于验证支付、订单、积分和订阅完整链路。
    """
    return PaymentService.confirm_sandbox_payment(
        user_id=user_id, payment_no=payment_no, request=request
    )


@checkout_router.post(
    "/payments/{payment_no}/alipay/sync", response_model=PaymentResponseSchema
)
@django_db_connection
def sync_alipay_payment(
    payment_no: str = Path(
        ..., min_length=1, max_length=64, description="骞冲彴鏀粯缂栧彿"
    ),
    user_id: int = Depends(get_current_user_id),
):
    """
    Query Alipay and reconcile the current user's payment when notify is delayed.
    """
    return PaymentService.sync_alipay_payment(user_id=user_id, payment_no=payment_no)


@checkout_router.post(
    "/payments/{payment_no}/wechat-pay/sync", response_model=PaymentResponseSchema
)
@django_db_connection
def sync_wechat_pay_payment(
    payment_no: str = Path(
        ..., min_length=1, max_length=64, description="骞冲彴鏀粯缂栧彿"
    ),
    user_id: int = Depends(get_current_user_id),
):
    """
    Query WeChat Pay and reconcile the current user's payment when notify is delayed.
    """
    return PaymentService.sync_wechat_pay_payment(
        user_id=user_id, payment_no=payment_no
    )


@orders_router.get("", response_model=OrderPageResponseSchema)
@django_db_connection
@consistent_billing_read
def list_orders(
    order_status: str | None = Query(
        default=None,
        alias="status",
        max_length=20,
        description=("订单状态：pending、paid、cancelled、expired、refunded"),
    ),
    order_type: str | None = Query(
        default=None,
        max_length=50,
        description=("订单类型：plan_purchase、point_recharge"),
    ),
    offset: int = Query(default=0, ge=0, description="分页偏移量"),
    limit: int = Query(default=20, ge=1, le=100, description="每页数量"),
    user_id: int = Depends(get_current_user_id),
):
    """
    分页查询当前用户订单。
    """
    return OrdersService.list_user_orders(
        user_id=user_id,
        status=order_status,
        order_type=order_type,
        offset=offset,
        limit=limit,
    )


@orders_router.get(
    "/payments/{payment_no}/status", response_model=PaymentSettlementSchema
)
@django_db_connection
@transaction.atomic
def get_payment_settlement_status(
    payment_no: str = Path(..., min_length=1, max_length=64),
    user_id: int = Depends(get_current_user_id),
):
    # Read existing ledger evidence only; return URLs never prove payment.
    return PointsCenterService.payment_status(user_id, payment_no)


@orders_router.get("/{order_no}", response_model=OrderDetailResponseSchema)
@django_db_connection
@consistent_billing_read
def get_order(
    order_no: str = Path(..., min_length=1, max_length=64, description="平台订单编号"),
    user_id: int = Depends(get_current_user_id),
):
    """
    查询当前用户订单详情。
    """
    return OrdersService.get_user_order(user_id=user_id, order_no=order_no)


@checkout_router.post("/{order_no}/cancel", response_model=OrderDetailResponseSchema)
@django_db_connection
def cancel_order(
    order_no: str = Path(..., min_length=1, max_length=64, description="平台订单编号"),
    user_id: int = Depends(get_current_user_id),
):
    """
    取消当前用户待支付订单。

    重复取消已取消或已过期订单时，
    返回订单当前状态。
    """
    return OrdersService.cancel_order(user_id=user_id, order_no=order_no)
